"""Uniform read API over the NetCDF-3 ``b2*.nc`` family.

``load_nc(path)`` reads through ``scipy.io.netcdf_file`` in the
container style of ``Ft44``/``Ft46``: ordered dimensions, a variable
table with metadata, eager in-memory data arrays.

Semantics pinned to the scipy reader:

- Dimension order is file order; the unlimited / record dimension
  surfaces as length ``None``.
- ``num_records`` is the header numrecs, 1000 on b2time.nc.
- The reader loads every variable eagerly at open; solps_reader
  **copies** the arrays, so they are detached from the file/mmap and
  writeable.  Dtypes keep the file's big-endian byte order (``>f8`` etc.)
  exactly as stored, the on-disk representation, not byteswapped.
- String attributes are Fortran blank-padded in the file (e.g.
  ``timesa:units = "s "``); solps_reader ``rstrip()``s them, the same
  convention as the fort.44/46 species labels.  Numeric attributes keep
  the reader's unwrapping of 1-element vectors to scalars.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from scipy.io import netcdf_file as NetCDFFile

from solps_reader.unknown_format import NEWER_READER

#: Files at or under this byte size copy directly from the mmap view; larger
#: files stream selected variables in bounded chunks so strided record reads
#: do not fault hundreds of megabytes of file pages into resident memory.
_MMAP_DIRECT_BYTES = 32 * 1024 * 1024

#: Target buffer size (bytes) for chunked NetCDF-3 reads and summaries.
_STREAM_CHUNK_BYTES = 8 * 1024 * 1024

#: dtype kinds whose values admit min/max statistics (NetCDF-3 char arrays
#: have kind 'S' and carry no numeric range).
_NUMERIC_KINDS = "buifc"


class NcFormatError(ValueError):
    """Raised when a file is not readable as NetCDF-3 classic."""


@dataclass(frozen=True)
class NcDim:
    """One file dimension; ``length`` ``None`` marks the unlimited one."""

    name: str
    length: int | None


@dataclass
class NcVariable:
    """One NetCDF variable with its metadata and eagerly-read data."""

    name: str
    #: Dimension names in declaration order.
    dims: tuple[str, ...]
    dtype: np.dtype
    #: Data shape with the record length filled in.
    shape: tuple[int, ...]
    data: np.ndarray
    attributes: dict[str, Any]
    #: Name of the file's unlimited dimension (``None`` if the file has
    #: none) — carried per-variable so ``is_record`` needs no file handle.
    record_dim: str | None

    @property
    def is_record(self) -> bool:
        """True when the first dimension is the unlimited dimension.

        Record variables are stored interleaved per record; their
        ``shape[0]`` equals the file's numrecs.
        """
        return self.record_dim is not None and self.dims[:1] == (self.record_dim,)

    @property
    def units(self) -> str | None:
        """``units`` attribute (rstripped), or ``None`` if absent."""
        value = self.attributes.get("units")
        return value if isinstance(value, str) else None

    @property
    def long_name(self) -> str | None:
        """``long_name`` attribute (rstripped), or ``None`` if absent."""
        value = self.attributes.get("long_name")
        return value if isinstance(value, str) else None


@dataclass
class NcFile:
    """A parsed ``b2*.nc`` file: dimensions, variables, global attributes."""

    path: Path
    #: File dimensions in file order.
    dimensions: list[NcDim]
    #: Variables in file order.
    variables: dict[str, NcVariable]
    #: Header numrecs, the number of records along the unlimited
    #: dimension.
    num_records: int
    attributes: dict[str, Any]

    @property
    def record_dimension(self) -> str | None:
        """Name of the unlimited dimension, or ``None`` if there is none."""
        return next((d.name for d in self.dimensions if d.length is None), None)

    def keys(self) -> list[str]:
        """Variable names in file order."""
        return list(self.variables)

    def variable(self, name: str) -> NcVariable:
        """Return the variable ``name``.

        Raises ``KeyError`` listing the available names on a miss
        (mirrors ``Ft44.field``; reused by the CLI).
        """
        try:
            return self.variables[name]
        except KeyError:
            raise KeyError(
                f"no NetCDF variable {name!r} in {self.path}; "
                f"available: {self.keys()}. {NEWER_READER}"
            ) from None

    def __getitem__(self, name: str) -> np.ndarray:
        """``nc['timesa']`` -> the variable's data array."""
        return self.variable(name).data

    def time_traces(self) -> list[str]:
        """Names of 1-D variables spanning the record dimension, file order.

        These are the solver-convergence traces plots (e.g.
        ``timesa``, ``tmne``, ``tmte`` on b2time.nc).  Multi-dimensional
        record variables (``tab3dl(time,natm,nybl)``) and fixed 1-D
        coordinates (``dsi(nyi)``) are excluded by definition: one
        dimension, and it is the unlimited one.
        """
        record = self.record_dimension
        if record is None:
            return []
        return [n for n, v in self.variables.items() if v.dims == (record,)]


def _clean_attributes(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize attribute values for the solps_reader API.

    NC_CHAR attributes carry Fortran blank padding in the file (e.g.
    ``"s "``, ``"  "``); scipy's reader hands them back as raw bytes, so
    they are decoded here (UTF-8 with replacement, the convention the
    removed vendored reader used) and rstripped, like the species labels
    in fort.44/46.  numpy scalars become plain Python scalars; anything
    else (numeric attribute vectors) is kept.
    """
    cleaned: dict[str, Any] = {}
    for key, value in raw.items():
        if isinstance(value, bytes):
            value = value.decode("utf-8", "replace")
        if isinstance(value, str):
            cleaned[key] = value.rstrip()
        elif isinstance(value, np.generic):
            cleaned[key] = value.item()
        else:
            cleaned[key] = value
    return cleaned


@dataclass(frozen=True)
class NcVarSummary:
    """Streamed metadata and finite range for one NetCDF variable."""

    name: str
    dims: tuple[str, ...]
    dtype: np.dtype
    shape: tuple[int, ...]
    size: int
    vmin: Any
    vmax: Any
    has_finite: bool
    is_numeric: bool


@dataclass(frozen=True)
class NcSummary:
    """Streamed NetCDF overview computed without retaining variable arrays."""

    path: Path
    dimensions: list[NcDim]
    variables: list[NcVarSummary]
    num_records: int
    attributes: dict[str, Any]


@dataclass(frozen=True)
class _VarLayout:
    name: str
    dims: tuple[str, ...]
    dtype: np.dtype
    shape: tuple[int, ...]
    attributes: dict[str, Any]
    is_record: bool
    offset: int
    strides: tuple[int, ...]


def _open_netcdf(path: Path) -> NetCDFFile:
    try:
        return NetCDFFile(str(path), mode="r", mmap=True)
    except (TypeError, ValueError, OSError) as exc:
        raise NcFormatError(
            f"{path}: not a readable NetCDF-3 classic file ({exc})"
        ) from exc


def _inspect_layouts(
    f: NetCDFFile,
    record_dim: str | None,
    wanted: set[str] | None = None,
    max_ndim: int | None = None,
) -> tuple[list[_VarLayout], int | None]:
    """Collect variable layouts without touching data pages."""
    mm_buf = getattr(f, "_mm_buf", None)
    mm_start = (
        int(mm_buf.__array_interface__["data"][0])
        if mm_buf is not None
        else None
    )
    layouts: list[_VarLayout] = []
    for name, var in f.variables.items():
        dims = tuple(var.dimensions)
        if wanted is not None and name not in wanted:
            continue
        if max_ndim is not None and len(dims) > max_ndim:
            continue
        arr = var.data
        offset = (
            int(arr.__array_interface__["data"][0]) - mm_start
            if mm_start is not None
            else -1
        )
        layouts.append(
            _VarLayout(
                name=name,
                dims=dims,
                dtype=np.dtype(arr.dtype),
                shape=tuple(var.shape),
                attributes=_clean_attributes(var._attributes),
                is_record=(record_dim is not None and dims[:1] == (record_dim,)),
                offset=offset,
                strides=tuple(arr.strides),
            )
        )
        del arr
    return layouts, mm_start


def _read_fixed_array(fp, layout: _VarLayout) -> np.ndarray:
    """Read one non-record variable contiguously from an open file."""
    count = int(np.prod(layout.shape, dtype=np.int64)) if layout.shape else 1
    if count == 0:
        return np.empty(layout.shape, dtype=layout.dtype)
    nbytes = count * layout.dtype.itemsize
    fp.seek(layout.offset)
    raw = fp.read(nbytes)
    if len(raw) < nbytes:
        raise NcFormatError(
            f"{fp.name}: unexpected end of file reading {layout.name!r}"
        )
    return np.frombuffer(raw, dtype=layout.dtype, count=count).reshape(
        layout.shape
    ).copy()


def _read_record_arrays(
    fp, layouts: list[_VarLayout], num_records: int
) -> dict[str, np.ndarray]:
    """Read selected record variables in bounded sequential chunks."""
    out = {
        lay.name: np.empty(lay.shape, dtype=lay.dtype) for lay in layouts
    }
    active = [lay for lay in layouts if out[lay.name].size > 0 and num_records > 0]
    if not active:
        return out
    if num_records == 1:
        for lay in active:
            nbytes = int(out[lay.name].size) * lay.dtype.itemsize
            fp.seek(lay.offset)
            raw = fp.read(nbytes)
            if len(raw) < nbytes:
                raise NcFormatError(
                    f"{fp.name}: unexpected end of file reading {lay.name!r}"
                )
            out[lay.name][...] = np.frombuffer(
                raw, dtype=lay.dtype
            ).reshape(lay.shape)
        return out

    recsize = active[0].strides[0]
    base_off = min(lay.offset for lay in active)
    end_in_rec = max(
        lay.offset
        + int(np.prod(lay.shape[1:], dtype=np.int64) if len(lay.shape) > 1 else 1)
        * lay.dtype.itemsize
        for lay in active
    ) - base_off

    if recsize <= _STREAM_CHUNK_BYTES and recsize > 0:
        recs_per_chunk = max(1, _STREAM_CHUNK_BYTES // recsize)
        raw_buf = bytearray(recs_per_chunk * recsize)
        mv = memoryview(raw_buf)
        fp.seek(base_off)
        done = 0
        while done < num_records:
            cnt = min(recs_per_chunk, num_records - done)
            nbytes = (
                (cnt - 1) * recsize + end_in_rec
                if done + cnt == num_records
                else cnt * recsize
            )
            got = fp.readinto(mv[:nbytes])
            if got is None or got < nbytes:
                raise NcFormatError(
                    f"{fp.name}: unexpected end of file reading records"
                )
            for lay in active:
                rel = lay.offset - base_off
                view = np.ndarray(
                    shape=(cnt, *lay.shape[1:]),
                    dtype=lay.dtype,
                    buffer=mv[rel:],
                    strides=(recsize, *lay.strides[1:]),
                )
                out[lay.name][done : done + cnt] = view
            done += cnt
    else:
        for lay in active:
            slice_count = (
                int(np.prod(lay.shape[1:], dtype=np.int64))
                if len(lay.shape) > 1
                else 1
            )
            slice_bytes = slice_count * lay.dtype.itemsize
            step_stride = lay.strides[0]
            target = out[lay.name]
            for r in range(num_records):
                fp.seek(lay.offset + r * step_stride)
                raw = fp.read(slice_bytes)
                if len(raw) < slice_bytes:
                    raise NcFormatError(
                        f"{fp.name}: unexpected end of file reading {lay.name!r}"
                    )
                target[r] = np.frombuffer(
                    raw, dtype=lay.dtype, count=slice_count
                ).reshape(lay.shape[1:])
    return out


def _update_minmax(chunk: np.ndarray, vmin: Any, vmax: Any) -> tuple[Any, Any]:
    finite = chunk[np.isfinite(chunk)]
    if finite.size == 0:
        return vmin, vmax
    cmin = finite.min()
    cmax = finite.max()
    if vmin is None or cmin < vmin:
        vmin = cmin
    if vmax is None or cmax > vmax:
        vmax = cmax
    return vmin, vmax


def _stream_fixed_minmax(fp, lay: _VarLayout) -> tuple[Any, Any, bool]:
    size = int(np.prod(lay.shape, dtype=np.int64)) if lay.shape else 1
    if lay.dtype.kind not in _NUMERIC_KINDS or size == 0:
        return None, None, False
    elems_per_chunk = max(1, _STREAM_CHUNK_BYTES // lay.dtype.itemsize)
    fp.seek(lay.offset)
    vmin = vmax = None
    rem = size
    while rem > 0:
        take = min(rem, elems_per_chunk)
        nbytes = take * lay.dtype.itemsize
        raw = fp.read(nbytes)
        if len(raw) < nbytes:
            raise NcFormatError(
                f"{fp.name}: unexpected end of file reading {lay.name!r}"
            )
        chunk = np.frombuffer(raw, dtype=lay.dtype, count=take)
        vmin, vmax = _update_minmax(chunk, vmin, vmax)
        rem -= take
    return vmin, vmax, vmin is not None


def nc_variable_names(path: str | Path) -> list[str]:
    """Return NetCDF-3 variable names in file order without reading data."""
    path = Path(path)
    f = _open_netcdf(path)
    try:
        return list(f.variables.keys())
    finally:
        f.close()


def summarize_nc(path: str | Path) -> NcSummary:
    """Compute a NetCDF-3 variable summary while streaming data in bounded chunks."""
    path = Path(path)
    f = _open_netcdf(path)
    try:
        dimensions = [NcDim(name, length) for name, length in f.dimensions.items()]
        record_dim = next(
            (d.name for d in dimensions if d.length is None), None
        )
        num_records = f._recs
        attributes = _clean_attributes(f._attributes)
        layouts, mm_start = _inspect_layouts(f, record_dim)
        if mm_start is None:
            # Fallback when scipy did not back variables with an mmap buffer.
            summaries: list[NcVarSummary] = []
            for lay in layouts:
                arr = f.variables[lay.name].data
                is_num = lay.dtype.kind in _NUMERIC_KINDS
                if is_num and arr.size > 0:
                    vmin, vmax = _update_minmax(arr, None, None)
                else:
                    vmin = vmax = None
                summaries.append(
                    NcVarSummary(
                        name=lay.name,
                        dims=lay.dims,
                        dtype=lay.dtype,
                        shape=lay.shape,
                        size=int(arr.size),
                        vmin=vmin,
                        vmax=vmax,
                        has_finite=(vmin is not None),
                        is_numeric=is_num,
                    )
                )
                del arr
            return NcSummary(
                path=path,
                dimensions=dimensions,
                variables=summaries,
                num_records=num_records,
                attributes=attributes,
            )
    finally:
        f.close()

    stats: dict[str, tuple[Any, Any, bool]] = {}
    fixed = [lay for lay in layouts if not lay.is_record]
    records = [lay for lay in layouts if lay.is_record]
    with open(path, "rb") as fp:
        for lay in fixed:
            stats[lay.name] = _stream_fixed_minmax(fp, lay)

        num_rec_lays = [
            lay
            for lay in records
            if lay.dtype.kind in _NUMERIC_KINDS
            and num_records > 0
            and (int(np.prod(lay.shape, dtype=np.int64)) if lay.shape else 1) > 0
        ]
        for lay in records:
            stats[lay.name] = (None, None, False)

        if num_rec_lays:
            acc: dict[str, list[Any]] = {lay.name: [None, None] for lay in num_rec_lays}
            if num_records == 1:
                for lay in num_rec_lays:
                    vmin, vmax, ok = _stream_fixed_minmax(fp, lay)
                    stats[lay.name] = (vmin, vmax, ok)
            else:
                recsize = num_rec_lays[0].strides[0]
                base_off = min(lay.offset for lay in num_rec_lays)
                end_in_rec = max(
                    lay.offset
                    + int(np.prod(lay.shape[1:], dtype=np.int64) if len(lay.shape) > 1 else 1)
                    * lay.dtype.itemsize
                    for lay in num_rec_lays
                ) - base_off
                if recsize <= _STREAM_CHUNK_BYTES and recsize > 0:
                    recs_per_chunk = max(1, _STREAM_CHUNK_BYTES // recsize)
                    raw_buf = bytearray(recs_per_chunk * recsize)
                    mv = memoryview(raw_buf)
                    fp.seek(base_off)
                    done = 0
                    while done < num_records:
                        cnt = min(recs_per_chunk, num_records - done)
                        nbytes = (
                            (cnt - 1) * recsize + end_in_rec
                            if done + cnt == num_records
                            else cnt * recsize
                        )
                        got = fp.readinto(mv[:nbytes])
                        if got is None or got < nbytes:
                            raise NcFormatError(
                                f"{path}: unexpected end of file reading records"
                            )
                        for lay in num_rec_lays:
                            rel = lay.offset - base_off
                            view = np.ndarray(
                                shape=(cnt, *lay.shape[1:]),
                                dtype=lay.dtype,
                                buffer=mv[rel:],
                                strides=(recsize, *lay.strides[1:]),
                            )
                            pair = acc[lay.name]
                            pair[0], pair[1] = _update_minmax(view, pair[0], pair[1])
                        done += cnt
                else:
                    for lay in num_rec_lays:
                        slice_count = (
                            int(np.prod(lay.shape[1:], dtype=np.int64))
                            if len(lay.shape) > 1
                            else 1
                        )
                        slice_bytes = slice_count * lay.dtype.itemsize
                        step_stride = lay.strides[0]
                        pair = acc[lay.name]
                        for r in range(num_records):
                            fp.seek(lay.offset + r * step_stride)
                            raw = fp.read(slice_bytes)
                            if len(raw) < slice_bytes:
                                raise NcFormatError(
                                    f"{path}: unexpected end of file reading {lay.name!r}"
                                )
                            chunk = np.frombuffer(
                                raw, dtype=lay.dtype, count=slice_count
                            )
                            pair[0], pair[1] = _update_minmax(chunk, pair[0], pair[1])
                for lay in num_rec_lays:
                    vmin, vmax = acc[lay.name]
                    stats[lay.name] = (vmin, vmax, vmin is not None)

    summaries = []
    for lay in layouts:
        vmin, vmax, ok = stats[lay.name]
        size = int(np.prod(lay.shape, dtype=np.int64)) if lay.shape else 1
        summaries.append(
            NcVarSummary(
                name=lay.name,
                dims=lay.dims,
                dtype=lay.dtype,
                shape=lay.shape,
                size=size,
                vmin=vmin,
                vmax=vmax,
                has_finite=ok,
                is_numeric=(lay.dtype.kind in _NUMERIC_KINDS),
            )
        )
    return NcSummary(
        path=path,
        dimensions=dimensions,
        variables=summaries,
        num_records=num_records,
        attributes=attributes,
    )


def load_nc(
    path: str | Path,
    variables: Collection[str] | None = None,
    max_ndim: int | None = None,
) -> NcFile:
    """Read a NetCDF-3 classic file into an :class:`NcFile`.

    Opens the file with ``mmap=True`` and copies only the requested
    variables (all variables by default; narrow with ``variables`` and/or
    ``max_ndim``) into detached, writeable NumPy arrays before closing the
    file.  A file that is not NetCDF-3 classic (bad magic or a broken
    header) raises :class:`NcFormatError`.
    """
    path = Path(path)
    wanted = set(variables) if variables is not None else None
    f = _open_netcdf(path)
    try:
        dimensions = [NcDim(name, length) for name, length in f.dimensions.items()]
        record_dim = next(
            (d.name for d in dimensions if d.length is None), None
        )
        num_records = f._recs
        attributes = _clean_attributes(f._attributes)
        layouts, mm_start = _inspect_layouts(
            f, record_dim, wanted=wanted, max_ndim=max_ndim
        )
        file_size = path.stat().st_size if path.is_file() else 0
        use_direct = mm_start is None or file_size <= _MMAP_DIRECT_BYTES
        if use_direct:
            loaded: dict[str, NcVariable] = {}
            for lay in layouts:
                var = f.variables[lay.name]
                # copy: detaches from mmap/file so arrays stay valid and
                # writeable after close (mmap data is ACCESS_READ-only)
                data = np.array(var.data, copy=True)
                del var
                loaded[lay.name] = NcVariable(
                    name=lay.name,
                    dims=lay.dims,
                    dtype=lay.dtype,
                    shape=lay.shape,
                    data=data,
                    attributes=lay.attributes,
                    record_dim=record_dim,
                )
            return NcFile(
                path=path,
                dimensions=dimensions,
                variables=loaded,
                num_records=num_records,
                attributes=attributes,
            )
    finally:
        f.close()

    fixed_layouts = [lay for lay in layouts if not lay.is_record]
    record_layouts = [lay for lay in layouts if lay.is_record]
    arrays: dict[str, np.ndarray] = {}
    with open(path, "rb") as fp:
        for lay in fixed_layouts:
            arrays[lay.name] = _read_fixed_array(fp, lay)
        if record_layouts:
            arrays.update(_read_record_arrays(fp, record_layouts, num_records))

    loaded = {
        lay.name: NcVariable(
            name=lay.name,
            dims=lay.dims,
            dtype=lay.dtype,
            shape=lay.shape,
            data=arrays[lay.name],
            attributes=lay.attributes,
            record_dim=record_dim,
        )
        for lay in layouts
    }
    return NcFile(
        path=path,
        dimensions=dimensions,
        variables=loaded,
        num_records=num_records,
        attributes=attributes,
    )
