# Test whether required environment variables are set
# If not, attempt to determine them automatically

UNAME := $(shell uname)

# Identify HOST_NAME
ifndef HOST_NAME
  ifneq ($(UNAME),Darwin)
  # Assuming to work on some HPC cluster
    ifeq ($(shell [ -e whereami ] && echo yes || echo no ),yes)
      # Identify host from whereami-script
      HOST_NAME = $(shell echo `./whereami|tail -1`)
      ifneq (,$(findstring UNKNOWN,${HOST_NAME}))
        # If no specific host identified, use default settings
        HOST_NAME = default
      endif
    else
      # If whereami-script not found, use default settings
      HOST_NAME = default
    endif
    export HOST_NAME
    ifeq (${HOST_NAME},default)
      $(warning HOST_NAME not recognized. Using ${HOST_NAME})
    endif
  else
  # Using MacOS, so assuming to work on a local device
    HOST_NAME = DARWIN
  endif
endif

# Identify compiler
ifndef COMPILER
  ifeq ($(shell [ -e default_compiler ] && echo yes || echo no ),yes)
    # Identify compiler from default_compiler-script
    COMPILER = $(shell echo `./default_compiler|tail -1`)
  else
    # If script not found, use default compiler ifort64
    COMPILER = ifort64
    $(warning Using default compiler ${COMPILER})
  endif
  export COMPILER
endif

# Set SOLPSTOP and SOLPSLIB if not already defined in the environment
export SOLPSTOP ?= ${PWD}
export SOLPSLIB ?= ${PWD}/lib/${HOST_NAME}.${COMPILER}

# Include compiler settings
MAKES = ${SOLPSTOP}/Makefile
ifeq ($(shell [ -e SETUP/config.${HOST_NAME}.${COMPILER} ] && echo yes || echo no ),yes)
  include SETUP/config.${HOST_NAME}.${COMPILER}
  MAKES += ${SOLPSTOP}/SETUP/setup.csh.${HOST_NAME}.${COMPILER} ${SOLPSTOP}/SETUP/config.${HOST_NAME}.${COMPILER}
else
  $(warning SETUP/config.${HOST_NAME}.${COMPILER} not found.)
endif
ifeq ($(shell [ -e SETUP/config.common.${COMPILER} ] && echo yes || echo no ),yes)
  include SETUP/config.common.${COMPILER}
  MAKES += ${SOLPSTOP}/SETUP/config.common.${COMPILER}
endif

# Include local compiler settings, if present
ifeq ($(shell [ -e SETUP/config.${HOST_NAME}.${COMPILER}.local ] && echo yes || echo no ),yes)
  include SETUP/config.${HOST_NAME}.${COMPILER}.local
  MAKES += ${SOLPSTOP}/SETUP/config.${HOST_NAME}.${COMPILER}.local
endif
ifeq ($(shell [ -e SETUP/setup.csh.${HOST_NAME}.${COMPILER}.local ] && echo yes || echo no ),yes)
  MAKES += ${SOLPSTOP}/SETUP/setup.csh.${HOST_NAME}.${COMPILER}.local
endif

MAKETAGS ?= ctags -e -f
export MAKETAGS

# Setup debug flags
EXT_DBG =
ifdef SOLPS_DEBUG
EXT_DBG = .debug
OPT_DBG = -DTRACE=ON
endif

# Setup MPI flags
EXT_MPI =
MPI_OPTS = USE_MPI=-DUSE_MPI SOLPS_MPI=yes
ifdef SOLPS_MPI
EXT_MPI = .mpi
OPT_MPI = -DMPI=ON
else
OPT_MPI = -DMPI=OFF
endif

# Setup OpenMP flag
EXT_OPENMP =
ifdef SOLPS_OPENMP
EXT_OPENMP = .openmp
OPT_OPENMP = -DOPENMP=ON
endif
OMP_OPTB = USE_OPENMP=-D_OPENMP SOLPS_OPENMP=yes
OMP_OPTE = USE_OPENMP=-DUSE_OPENMP SOLPS_OPENMP=yes

# B2.5 on OpenMP threads and Eirene on MPI ranks sharing the same CPUs
# (targets *_openmp_mpi_alt): B2.5 built with OpenMP and MPI, linked with
# the coupled Eirene built with MPI only
ALT_OPTS = SOLPS_OPENMP_MPI_ALT=yes

OPT_NOX = LD_GR="" LD_GKS=""

TOOLSHORT = ${HOST_NAME}.${COMPILER}
TOOLCHAIN = ${HOST_NAME}.${COMPILER}${EXT_OPENMP}${EXT_MPI}${EXT_DBG}

# Sentinel files for the eirene cmake builds.  cmake places libeirene.a in
# the build directory; this real-file target anchors the GRAPHICS=ON build.
# Each eirene_nox* build produces libeirene_nox.a (GRAPHICS=OFF) in the
# same directory by copying libeirene.a after the OFF cmake configure+build.
# Both library files are independent Make targets with separate recipes.
# Unconditional order-only rules (after the cmake/non-cmake endif below)
# prevent eirene* and eirene_nox* from running concurrently in the same
# build directory in both cmake and non-cmake modes.
LIBEIRENE_A            = modules/Eirene/builds/standalone.${TOOLCHAIN}/libeirene.a
LIBEIRENE_A_MPI        = modules/Eirene/builds/standalone.${TOOLSHORT}.mpi${EXT_DBG}/libeirene.a
LIBEIRENE_A_OPENMP     = modules/Eirene/builds/standalone.${TOOLSHORT}.openmp${EXT_DBG}/libeirene.a
LIBEIRENE_A_OPENMP_MPI = modules/Eirene/builds/standalone.${TOOLSHORT}.openmp.mpi${EXT_DBG}/libeirene.a
LIBEIRENE_A_NOX            = modules/Eirene/builds/standalone.${TOOLCHAIN}/libeirene_nox.a
LIBEIRENE_A_NOX_MPI        = modules/Eirene/builds/standalone.${TOOLSHORT}.mpi${EXT_DBG}/libeirene_nox.a
LIBEIRENE_A_NOX_OPENMP     = modules/Eirene/builds/standalone.${TOOLSHORT}.openmp${EXT_DBG}/libeirene_nox.a
LIBEIRENE_A_NOX_OPENMP_MPI = modules/Eirene/builds/standalone.${TOOLSHORT}.openmp.mpi${EXT_DBG}/libeirene_nox.a

ifdef LD_NETCDF
# Use actual exe file paths so parallel b25*/b25eirene* targets share a single
# real-file prerequisite, which GNU Make builds exactly once per invocation
# (unlike phony targets, which are re-run once per dependent in parallel builds).
NC_EXE_DIR   = ${SOLPSTOP}/scripts/${TOOLSHORT}
NCEXECS      = ${NC_EXE_DIR}/nc2text_simple.exe ${NC_EXE_DIR}/nc_reduce.exe
NCEXEC_NAMES = nc2text_simple nc_reduce
# Debug-mode NC executables.  NC_EXE_DIR deliberately omits the debug suffix
# so the two paths form a consistent pair: non-debug = TOOLSHORT,
# debug = TOOLSHORT.debug.  The debug NC executables are pre-built via
# real-file targets before b25*_debug / solps*_debug sub-makes start (see the
# b25%_debug / solps%_debug rules below), so those sub-makes find the non-debug
# NCEXECS files already present and skip rebuilding nc_reduce/nc2text_simple.
DEBUG_NC_EXE_DIR = ${SOLPSTOP}/scripts/${TOOLSHORT}.debug
DEBUG_NCEXECS    = ${DEBUG_NC_EXE_DIR}/nc_reduce.exe ${DEBUG_NC_EXE_DIR}/nc2text_simple.exe
endif
# B25_SERIAL: targets that must be built serially before the parallel compilation.
# nc exes are excluded here because they are already handled once at the outer
# level via NCEXECS (real file-path targets), before any b25*/b25eirene* recipe
# starts.  Including them here would cause b25 and b25eirene to re-invoke
# nc_reduce/nc2text_simple in parallel, racing on the shared standalone.* OBNDIR.
B25_SERIAL = mods

DEFLIBS =
DEGLIBS = -DGRAPHICS=ON
ifdef LIBGRS
DEGLIBS += -DLibGRS=${LIBGRS}
endif
ifdef LIBGKS
DEGLIBS += -DLibGKS=${LIBGKS}
endif
ifdef LIBX11
DEGLIBS += -DLibX11=${LIBX11}
endif
ifdef LIBXT
DEGLIBS += -DLibXt=${LIBXT}
endif
ifdef LIBZ
DEGLIBS += -DLibz=${LIBZ}
endif
ifdef LIBJSON
DEFLIBS += -DLibJSON=${LIBJSON}
endif
ifdef MODJSON
DEFLIBS += -DJSON_MODULES=${MODJSON}
endif
ifdef ADDLIBS
DEGLIBS += -DADD_LIBS="${ADDLIBS}"
endif
DEFOPTS =
ifdef LINK_OPTS
DEFOPTS += -DLINK_OPTIONS=${LINK_OPTS}
endif
ifdef FFLAGSEXTRA
DEFOPTS += -DFLAGS_EXTRA="${FFLAGSEXTRA}"
endif
ifdef SOLPS_DEBUG
DEFOPTS += -DCMAKE_BUILD_TYPE=Debug
endif
DEFMAKES = -DMAKES="${MAKES}"

CPLOPTS  = -DB25_EIRENE=ON
DIMENSIONS = 0
ifeq ($(shell [ -s modules/B2.5/src/modules/b2mod_dimensions.F ] && echo yes || echo no ),yes)
DIMENSIONS = 1
CPLOPTS += -DDIMENSIONS_MODULE=yes
endif

ifeq ($(UNAME),Darwin)
NO_CMAKE := 1
endif

# Check if a legacy SOLPS4 directory is present
SOLPS4 ?= ${SOLPSTOP}/../[sS][oO][lL][pP][sS]4.3
ifeq ($(shell [ -d ${SOLPS4} ] && echo yes || echo no ),no)
$(warning No SOLPS4 directory present at '${SOLPS4}'. SOLPS4-to-5 converters will not be built.)
SOLPS4_MISSING := yes
endif

# MAKEO is the recursive-make incantation used by per-module recipes.
# When invoked from a parallel top-level (e.g. `make -j 32 solps_nox`) and no
# explicit MAKE_OPTIONS=-jN was set, ${MAKE} alone propagates GNU make's
# jobserver to sub-makes so that compilation jobs are shared across modules
# rather than being capped to N per module. Setting MAKE_OPTIONS=-jN at the
# top level still works (legacy behaviour) but disables the jobserver and
# only parallelises within each individual sub-make.
MAKEO = ${MAKE} ${MAKE_OPTIONS}
MAKEF = ${MAKEO} -f config/Makefile
ifndef NO_CMAKE
MAKEE = ${MAKEO}
else
MAKEE = ${MAKEF}
endif
ifeq (${DIMENSIONS},1)
MAKEE += DIMENSIONS_MODULE=yes
endif
ifdef NO_CMAKE
MAKEC = ${MAKEE}
MAKEX = ${MAKEE} ${OPT_NOX}
else
ifndef NO_MPI
include ${SOLPSTOP}/modules/Eirene/builds/binRelease/mpi_version.mk
endif
ifdef SOLPS_MPI
OPT_MPI += -DMPI_VERSION=${MPI_VERSION}
ifdef OPEN_MPI
OPT_MPI += -DOPEN_MPI=${OPEN_MPI}
endif
endif
CMAKE_STEM = cmake ../../src -DEIRENE_INTERFACE=SOLPS_WG -DEIRENE_USER-ROUTINES=iter ${DEFLIBS} ${DEFOPTS} ${DEFMAKES}
CMAKX_STEM = ${CMAKE_STEM} -DGRAPHICS=OFF -DLibGRS="" -DLibGKS=""
MAKEC = FC=${FC} ${CMAKE_STEM} ${DEGLIBS}
MAKEM = FC="${MPI_FC}" ${CMAKE_STEM} ${DEGLIBS} -DMPI=ON -DMPI_VERSION=${MPI_VERSION}
MAKEX = FC=${FC} ${CMAKX_STEM}
MAKEY = FC="${MPI_FC}" ${CMAKX_STEM} -DMPI=ON -DMPI_VERSION=${MPI_VERSION}
ifdef OPEN_MPI
MAKEM += -DOPEN_MPI=${OPEN_MPI}
MAKEY += -DOPEN_MPI=${OPEN_MPI}
endif
# Special treatment to avoid using ifx with OpenMP options when ifort is available
ifneq (${FC},ifx)
MAKEN = ${MAKEC} -DMPI=OFF -DOPENMP=ON
MAKEP = ${MAKEM} -DOPENMP=ON
MAKEZ = ${MAKEX} -DMPI=OFF -DOPENMP=ON
MAKEA = ${MAKEY} -DOPENMP=ON
else
ifneq ($(shell command -v ifort 2>/dev/null),)
MAKEN = FC=ifort ${CMAKE_STEM} ${DEGLIBS} -DMPI=OFF -DOPENMP=ON
MAKEP = FC=ifort ${CMAKE_STEM} ${DEGLIBS} -DMPI=ON -DMPI_VERSION=${MPI_VERSION} -DOPENMP=ON
MAKEZ = FC=mpiifort ${CMAKX_STEM} -DMPI=OFF -DOPENMP=ON
MAKEA = FC=mpiifort ${CMAKX_STEM} -DMPI=ON -DMPI_VERSION=${MPI_VERSION} -DOPENMP=ON
else
MAKEN = ${MAKEC} -DMPI=OFF -DOPENMP=ON
MAKEP = ${MAKEM} -DOPENMP=ON
MAKEZ = ${MAKEX} -DMPI=OFF -DOPENMP=ON
MAKEA = ${MAKEY} -DOPENMP=ON
endif
ifdef OPEN_MPI
MAKEP += -DOPEN_MPI=${OPEN_MPI}
MAKEA += -DOPEN_MPI=${OPEN_MPI}
endif
endif
endif

# ---------------------------------------------------------------------------
# Multi-goal deduplication
# When several composite top-level goals are given on the same command line
# (e.g. "make all all_mpi all_openmp all_mpi_openmp") they share sub-targets
# such as carre, divgeo and manual.  Because phony targets are always
# considered out-of-date, parallel make (-jN) can launch those shared
# sub-targets concurrently – one for each goal chain – causing races inside
# sub-makes (e.g. the equtrn LISTOBJ file being written by two processes at
# the same time).
#
# The fix: define the prerequisite list of every composite target as a Make
# variable (_prereqs.<name>).  When more than one such target appears on the
# command line, compute the sorted union of all their prerequisites and attach
# a single real-file sentinel (.deduped.stamp) that depends on that union.
# A real-file target is built exactly once per invocation even with -jN, so
# all shared sub-targets are built in one parallel pass before any of the
# composite goals processes its own (now already-finished) prerequisite list.

_prereqs.solps             := carre divgeo b25eirene uinp triang amds manual
_prereqs.solps_openmp      := carre divgeo b25eirene_openmp uinp_openmp triang amds_openmp manual
_prereqs.solps_mpi         := carre divgeo b25eirene_mpi uinp_mpi triang_mpi amds_mpi manual
_prereqs.solps_openmp_mpi  := carre divgeo b25eirene_openmp_mpi uinp_openmp_mpi triang_mpi amds_openmp_mpi manual
_prereqs.solps_mpi_openmp  := $(_prereqs.solps_openmp_mpi)
_prereqs.nox               := carre_nox divgeo_nox b25eirene_nox uinp_nox triang_nox manual
_prereqs.nox_openmp        := carre_nox divgeo_nox b25eirene_nox_openmp uinp_nox_openmp triang_nox manual
_prereqs.nox_mpi           := carre_nox divgeo_nox b25eirene_nox_mpi uinp_nox_mpi triang_nox_mpi manual
_prereqs.nox_openmp_mpi    := carre_nox divgeo_nox b25eirene_nox_openmp_mpi uinp_nox_openmp_mpi triang_nox_mpi manual
_prereqs.nox_mpi_openmp    := $(_prereqs.nox_openmp_mpi)
_prereqs.all               := carre divgeo b25 eirene b25eirene uinp triang amds manual
_prereqs.all_openmp        := carre divgeo b25_openmp eirene_openmp b25eirene_openmp uinp_openmp triang amds_openmp manual
_prereqs.all_mpi           := carre divgeo b25_mpi eirene_mpi b25eirene_mpi uinp_mpi triang_mpi amds_mpi manual
_prereqs.all_openmp_mpi    := carre divgeo b25_openmp_mpi eirene_openmp_mpi b25eirene_openmp_mpi uinp_openmp_mpi triang_mpi amds_openmp_mpi manual
_prereqs.all_mpi_openmp    := $(_prereqs.all_openmp_mpi)
_prereqs.all_nox           := carre_nox divgeo_nox b25_nox eirene_nox b25eirene_nox uinp_nox triang_nox manual
_prereqs.all_nox_openmp    := carre_nox divgeo_nox b25_nox_openmp eirene_nox_openmp b25eirene_nox_openmp uinp_nox_openmp triang_nox manual
_prereqs.all_nox_mpi       := carre_nox divgeo_nox b25_nox_mpi eirene_nox_mpi b25eirene_nox_mpi uinp_nox_mpi triang_nox_mpi manual
_prereqs.all_nox_openmp_mpi := carre_nox divgeo_nox b25_nox_openmp_mpi eirene_nox_openmp_mpi b25eirene_nox_openmp_mpi uinp_nox_openmp_mpi triang_nox_mpi manual
_prereqs.all_openmp_nox    := $(_prereqs.all_nox_openmp)
_prereqs.all_mpi_nox       := $(_prereqs.all_nox_mpi)
_prereqs.all_nox_mpi_openmp    := $(_prereqs.all_nox_openmp_mpi)
_prereqs.all_openmp_mpi_nox    := $(_prereqs.all_nox_openmp_mpi)
_prereqs.all_mpi_openmp_nox    := $(_prereqs.all_nox_openmp_mpi)
_prereqs.solps_openmp_mpi_alt   := $(_prereqs.solps_openmp_mpi) b25eirene_openmp_mpi_alt
_prereqs.nox_openmp_mpi_alt     := $(_prereqs.nox_openmp_mpi) b25eirene_nox_openmp_mpi_alt
_prereqs.all_openmp_mpi_alt     := $(_prereqs.all_openmp_mpi) b25eirene_openmp_mpi_alt
_prereqs.all_nox_openmp_mpi_alt := $(_prereqs.all_nox_openmp_mpi) b25eirene_nox_openmp_mpi_alt

# All composite goals known to this deduplication mechanism
_composite_goals := solps solps_openmp solps_mpi solps_openmp_mpi solps_mpi_openmp \
                    nox nox_openmp nox_mpi nox_openmp_mpi nox_mpi_openmp \
                    all all_openmp all_mpi all_openmp_mpi all_mpi_openmp \
                    all_nox all_nox_openmp all_nox_mpi all_nox_openmp_mpi \
                    all_openmp_nox all_mpi_nox \
                    all_nox_mpi_openmp all_openmp_mpi_nox all_mpi_openmp_nox
_composite_goals += solps_openmp_mpi_alt nox_openmp_mpi_alt all_openmp_mpi_alt all_nox_openmp_mpi_alt

_active_composite := $(filter $(_composite_goals),$(MAKECMDGOALS))

# Only activate the deduplication when two or more composite goals are given.
ifneq ($(words $(_active_composite)),1)
ifneq ($(words $(_active_composite)),0)
_deduped_union := $(sort $(foreach _g,$(_active_composite),$(_prereqs.$(_g))))
.deduped.stamp: $(_deduped_union)
	@touch $@
$(_active_composite): .deduped.stamp
endif
endif
# ---------------------------------------------------------------------------

.PHONY: solps solps_nox solps_openmp solps_mpi solps_openmp_mpi solps_mpi_openmp \
        nox nox_openmp nox_mpi nox_openmp_mpi nox_mpi_openmp \
        all all_openmp all_mpi all_openmp_mpi all_mpi_openmp \
        all_nox all_nox_openmp all_nox_mpi all_nox_openmp_mpi all_nox_mpi_openmp all_mpi_nox \
        carre carre_nox divgeo divgeo_nox \
        b25 b25_openmp b25_mpi b25_openmp_mpi b25_mpi_openmp \
        b25_nox b25_nox_openmp b25_nox_mpi b25_nox_openmp_mpi b25_nox_mpi_openmp \
        b25_ig b25_all b25_all_mpi b25_all_openmp b25_all_openmp_mpi b25_all_mpi_openmp \
        eirene eirene_mpi eirene_openmp eirene_openmp_mpi \
        eirene_nox eirene_nox_mpi eirene_openmp_nox eirene_nox_openmp_mpi \
        b25eirene b25eirene_mpi b25eirene_openmp b25eirene_openmp_mpi b25eirene_mpi_openmp \
        b25eirene_nox b25eirene_nox_mpi b25eirene_ig b25eirene_all_mpi b25eirene_nox_mpi \
        uinp uinp_openmp uinp_mpi uinp_openmp_mpi uinp_mpi_openmp \
        uinp_nox uinp_nox_openmp uinp_nox_mpi uinp_nox_openmp_mpi uinp_nox_mpi_openmp \
        triang triang_nox triang_mpi triang_nox_mpi \
        amds amds_mpi amds_openmp amds_openmp_mpi \
        fxdr sonnet-light \
        nc2text_simple nc_reduce \
        b2sxdr manual local depend depend_nox tags listobj listobj_nox \
        clean clean_% debug %_debug \
        VERSION VERSION_nox help prereqs prereqs_debug prereqs_nox prereqs_nox_debug \
        nox_build nox_build_mpi nox_build_openmp nox_build_openmp_mpi nox_build_mpi_openmp \
        b25_diff_d b25_diff_b b25_tgt b25_adj b25_hess_tgt b25_diff_dd
.PHONY: solps_openmp_mpi_alt nox_openmp_mpi_alt all_openmp_mpi_alt all_nox_openmp_mpi_alt \
        b25eirene_openmp_mpi_alt b25eirene_nox_openmp_mpi_alt

DEFAULT: solps


# Basic compile targets
#----------------------


solps: divgeo b25eirene carre uinp triang amds manual

solps_nox: nox

solps_openmp: divgeo b25eirene_openmp carre uinp_openmp triang amds_openmp manual

solps_mpi: divgeo b25eirene_mpi carre uinp_mpi triang_mpi amds_mpi manual

solps_openmp_mpi: divgeo b25eirene_openmp_mpi carre uinp_openmp_mpi triang_mpi amds_openmp_mpi manual

solps_mpi_openmp: solps_openmp_mpi

solps_openmp_mpi_alt: divgeo b25eirene_openmp_mpi b25eirene_openmp_mpi_alt carre uinp_openmp_mpi triang_mpi amds_openmp_mpi manual

nox: divgeo_nox b25eirene_nox carre_nox uinp_nox triang_nox manual

nox_openmp: divgeo_nox b25eirene_nox_openmp carre_nox uinp_nox_openmp triang_nox manual

solps_nox_openmp: nox_openmp

solps_openmp_nox: nox_openmp

nox_mpi: divgeo_nox b25eirene_nox_mpi carre_nox uinp_nox_mpi triang_nox_mpi manual

solps_nox_mpi: nox_mpi

solps_mpi_nox: nox_mpi

nox_openmp_mpi: divgeo_nox b25eirene_nox_openmp_mpi carre_nox uinp_nox_openmp_mpi triang_nox_mpi manual

nox_mpi_openmp: nox_openmp_mpi

nox_openmp_mpi_alt: divgeo_nox b25eirene_nox_openmp_mpi b25eirene_nox_openmp_mpi_alt carre_nox uinp_nox_openmp_mpi triang_nox_mpi manual

solps_openmp_mpi_nox: nox_openmp_mpi

solps_mpi_openmp_nox: nox_openmp_mpi

solps_nox_openmp_mpi: nox_openmp_mpi

solps_nox_mpi_openmp: nox_openmp_mpi

all: divgeo b25 eirene b25eirene carre uinp triang amds manual

all_nox: divgeo_nox b25_nox eirene_nox b25eirene_nox carre_nox uinp_nox triang_nox manual

all_openmp: divgeo b25_openmp eirene_openmp b25eirene_openmp carre uinp_openmp triang amds_openmp manual

all_mpi: divgeo b25_mpi eirene_mpi b25eirene_mpi carre uinp_mpi triang_mpi amds_mpi manual

all_nox_openmp: divgeo_nox b25_nox_openmp eirene_nox_openmp b25eirene_nox_openmp carre_nox uinp_nox_openmp triang_nox manual

all_openmp_nox: all_nox_openmp

all_nox_mpi: divgeo_nox b25_nox_mpi eirene_nox_mpi b25eirene_nox_mpi carre_nox uinp_nox_mpi triang_nox_mpi manual

all_mpi_nox: all_nox_mpi

all_openmp_mpi: divgeo b25_openmp_mpi eirene_openmp_mpi b25eirene_openmp_mpi carre uinp_openmp_mpi triang_mpi amds_openmp_mpi manual

all_mpi_openmp: all_openmp_mpi

all_openmp_mpi_alt: divgeo b25_openmp_mpi eirene_openmp_mpi b25eirene_openmp_mpi b25eirene_openmp_mpi_alt carre uinp_openmp_mpi triang_mpi amds_openmp_mpi manual

all_nox_openmp_mpi: divgeo_nox b25_nox_openmp_mpi eirene_nox_openmp_mpi b25eirene_nox_openmp_mpi carre_nox uinp_nox_openmp_mpi triang_nox_mpi manual

all_nox_mpi_openmp: all_nox_openmp_mpi

all_nox_openmp_mpi_alt: divgeo_nox b25_nox_openmp_mpi eirene_nox_openmp_mpi b25eirene_nox_openmp_mpi b25eirene_nox_openmp_mpi_alt carre_nox uinp_nox_openmp_mpi triang_nox_mpi manual

all_openmp_mpi_nox: all_nox_openmp_mpi

all_mpi_openmp_nox: all_nox_openmp_mpi

carre2: carre

carre:
	cd modules/Carre2; ${MAKE}

carre_nox:
	cd modules/Carre2; ${MAKE} NCARG_ROOT="" LD_NCARG=""

divgeo:
ifndef NO_MOTIF
	+cd modules/DivGeo;         ${MAKEO}
else
	$(warning DivGeo will not be compiled because Motif library is not installed.)
endif
	+cd modules/DivGeo/equtrn;  ${MAKEO}
	+cd modules/DivGeo/convert; ${MAKEO}

divgeo_nox:
	+cd modules/DivGeo/equtrn;  ${MAKEO}
	+cd modules/DivGeo/convert; ${MAKEO}

ifndef NO_CMAKE

# Each eirene* cmake build is anchored to a real-file target (libeirene.a).
# GNU Make builds real-file targets at most once per invocation, so when
# multiple top-level targets run in parallel, the cmake build directory
# is entered only once for the initial full build.
#
# eirene_nox* always reconfigures cmake to GRAPHICS=OFF and copies the
# resulting libeirene.a to libeirene_nox.a.  eirene* then reconfigures
# cmake back to GRAPHICS=ON before the incremental make.  Two cmake
# processes in the same directory simultaneously would corrupt build.make;
# the order-only rules added after the endif block below ensure that
# eirene_nox* always completes before eirene* starts its cmake configure.

${LIBEIRENE_A}:
	@-mkdir -p modules/Eirene/builds/standalone.${TOOLCHAIN}
	+cd modules/Eirene/builds/standalone.${TOOLCHAIN}; ${MAKEC} ${OPT_MPI} ${OPT_OPENMP} ${OPT_DBG}; ${MAKEO}

eirene: ${LIBEIRENE_A}
	+cd modules/Eirene/builds/standalone.${TOOLCHAIN}; ${MAKEC} ${OPT_MPI} ${OPT_OPENMP} ${OPT_DBG}; ${MAKEO}

${LIBEIRENE_A_MPI}:
	@-mkdir -p modules/Eirene/builds/standalone.${TOOLSHORT}.mpi${EXT_DBG}
	+cd modules/Eirene/builds/standalone.${TOOLSHORT}.mpi${EXT_DBG}; ${MAKEM} ${OPT_DBG}; ${MAKEO}

eirene_mpi: ${LIBEIRENE_A_MPI}
	+cd modules/Eirene/builds/standalone.${TOOLSHORT}.mpi${EXT_DBG}; ${MAKEM} ${OPT_DBG}; ${MAKEO}

${LIBEIRENE_A_OPENMP}:
	@-mkdir -p modules/Eirene/builds/standalone.${TOOLSHORT}.openmp${EXT_DBG}
	+cd modules/Eirene/builds/standalone.${TOOLSHORT}.openmp${EXT_DBG}; ${MAKEN} ${OPT_DBG}; ${MAKEO}

eirene_openmp: ${LIBEIRENE_A_OPENMP}
	+cd modules/Eirene/builds/standalone.${TOOLSHORT}.openmp${EXT_DBG}; ${MAKEN} ${OPT_DBG}; ${MAKEO}

${LIBEIRENE_A_OPENMP_MPI}:
	@-mkdir -p modules/Eirene/builds/standalone.${TOOLSHORT}.openmp.mpi${EXT_DBG}
	+cd modules/Eirene/builds/standalone.${TOOLSHORT}.openmp.mpi${EXT_DBG}; ${MAKEP} ${OPT_DBG}; ${MAKEO}

eirene_openmp_mpi: ${LIBEIRENE_A_OPENMP_MPI}
	+cd modules/Eirene/builds/standalone.${TOOLSHORT}.openmp.mpi${EXT_DBG}; ${MAKEP} ${OPT_DBG}; ${MAKEO}

eirene_nox: | ${LIBEIRENE_A}
	@-mkdir -p modules/Eirene/builds/standalone.${TOOLCHAIN}
	+cd modules/Eirene/builds/standalone.${TOOLCHAIN}; ${MAKEX} ${OPT_MPI} ${OPT_OPENMP} ${OPT_DBG}; ${MAKEO}; \
	cp libeirene.a libeirene_nox.a

eirene_nox_mpi: | ${LIBEIRENE_A_MPI}
	@-mkdir -p modules/Eirene/builds/standalone.${TOOLSHORT}.mpi${EXT_DBG}
	+cd modules/Eirene/builds/standalone.${TOOLSHORT}.mpi${EXT_DBG}; ${MAKEY} ${OPT_DBG}; ${MAKEO}; \
	cp libeirene.a libeirene_nox.a

eirene_nox_openmp: | ${LIBEIRENE_A_OPENMP}
	@-mkdir -p modules/Eirene/builds/standalone.${TOOLSHORT}.openmp${EXT_DBG}
	+cd modules/Eirene/builds/standalone.${TOOLSHORT}.openmp${EXT_DBG}; ${MAKEZ} ${OPT_DBG}; ${MAKEO}; \
	cp libeirene.a libeirene_nox.a

eirene_nox_openmp_mpi: | ${LIBEIRENE_A_OPENMP_MPI}
	@-mkdir -p modules/Eirene/builds/standalone.${TOOLSHORT}.openmp.mpi${EXT_DBG}
	+cd modules/Eirene/builds/standalone.${TOOLSHORT}.openmp.mpi${EXT_DBG}; ${MAKEA} ${OPT_DBG}; ${MAKEO}; \
	cp libeirene.a libeirene_nox.a

else

eirene:
	+cd modules/Eirene; ${MAKEE}

eirene_mpi:
	+cd modules/Eirene; ${MAKEE} ${MPI_OPTS}

eirene_openmp:
	+cd modules/Eirene; ${MAKEE} ${OMP_OPTE}

eirene_openmp_mpi:
	+cd modules/Eirene; ${MAKEE} ${OMP_OPTE} ${MPI_OPTS}

eirene_nox:
	+cd modules/Eirene; ${MAKEE} ${OPT_NOX}

eirene_nox_mpi:
	+cd modules/Eirene; ${MAKEE} ${MPI_OPTS} ${OPT_NOX}

eirene_nox_openmp:
	+cd modules/Eirene; ${MAKEE} ${OMP_OPTE} ${OPT_NOX}

eirene_nox_openmp_mpi:
	+cd modules/Eirene; ${MAKEE} ${OMP_OPTE} ${MPI_OPTS} ${OPT_NOX}

endif

eirene_mpi_openmp: eirene_openmp_mpi

eirene_nox_mpi_openmp: eirene_nox_openmp_mpi

b25: ${NCEXECS}
	cd modules/B2.5; ${MAKE} ${B25_SERIAL}
	+cd modules/B2.5; ${MAKEO}

b25_diff_d: ${NCEXECS}
	cd modules/B2.5; ${MAKE} DIFF_D

b25_diff_b: ${NCEXECS}
	cd modules/B2.5; ${MAKE} DIFF_B

b25_diff_dd: ${NCEXECS}
	cd modules/B2.5; ${MAKE} DIFF_DD

b25_tgt: ${NCEXECS}
	cd modules/B2.5; ${MAKE} TANGENT TGT=yes

b25_adj: ${NCEXECS}
	cd modules/B2.5; ${MAKE} ADJOINT ADJ=yes

b25_hess_tgt: ${NCEXECS}
	cd modules/B2.5; ${MAKE} HESS_TGT HESS_TGT=yes

b25_all: ${NCEXECS}
ifndef SOLPS4_MISSING
	cd modules/solps4-5; ${MAKE} links
endif
	cd modules/B2.5;     ${MAKE} ${B25_SERIAL}
	+cd modules/B2.5;    ${MAKEO} ALL

b25_openmp: ${NCEXECS}
	cd modules/B2.5; ${MAKE} ${OMP_OPTB} ${B25_SERIAL}
	+cd modules/B2.5; ${MAKEO} ${OMP_OPTB}

b25_mpi: ${NCEXECS}
	cd modules/B2.5; ${MAKE} ${MPI_OPTS} ${B25_SERIAL}
	+cd modules/B2.5; ${MAKEO} ${MPI_OPTS}

b25_openmp_mpi: ${NCEXECS}
	cd modules/B2.5; ${MAKE} ${OMP_OPTB} ${MPI_OPTS} ${B25_SERIAL}
	+cd modules/B2.5; ${MAKEO} ${OMP_OPTB} ${MPI_OPTS}

b25_mpi_openmp: b25_openmp_mpi

b25_nox: ${NCEXECS}
	cd modules/B2.5; ${MAKE} ${B25_SERIAL}
	+cd modules/B2.5; ${MAKEO} NOPLOT

b25_ig: ${NCEXECS}
	cd modules/B2.5; ${MAKE} USE_IMPGYRO=-DUSE_IMPGYRO ${B25_SERIAL}
	+cd modules/B2.5; ${MAKEO} USE_IMPGYRO=-DUSE_IMPGYRO

b25_all_openmp: ${NCEXECS}
ifndef SOLPS4_MISSING
	cd modules/solps4-5; ${MAKE} SOLPS_OPENMP=yes links
endif
	cd modules/B2.5;     ${MAKE} ${OMP_OPTB} ${B25_SERIAL}
	+cd modules/B2.5;    ${MAKEO} ${OMP_OPTB}

b25_nox_openmp: ${NCEXECS}
	cd modules/B2.5; ${MAKE} ${OMP_OPTB} ${B25_SERIAL}
	+cd modules/B2.5; ${MAKEO} ${OMP_OPTB} NOPLOT

b25_openmp_nox: b25_nox_openmp

b25_nox_mpi: ${NCEXECS}
	cd modules/B2.5; ${MAKE} ${MPI_OPTS} ${B25_SERIAL}
	+cd modules/B2.5; ${MAKEO} ${MPI_OPTS} NOPLOT

b25_mpi_nox: b25_nox_mpi

b25_nox_openmp_mpi: ${NCEXECS}
	cd modules/B2.5; ${MAKE} ${OMP_OPTB} ${MPI_OPTS} ${B25_SERIAL}
	+cd modules/B2.5; ${MAKEO} ${OMP_OPTB} ${MPI_OPTS} NOPLOT

b25_nox_mpi_openmp: b25_nox_openmp_mpi

b25_mpi_openmp_nox: b25_nox_openmp_mpi

b25_openmp_mpi_nox: b25_nox_openmp_mpi

b25_all_mpi: ${NCEXECS}
ifndef SOLPS4_MISSING
	cd modules/solps4-5; ${MAKE} SOLPS_MPI=yes links
endif
	cd modules/B2.5;     ${MAKE} ${MPI_OPTS} ${B25_SERIAL}
	+cd modules/B2.5;    ${MAKEO} ${MPI_OPTS} ALL

b25_all_openmp_mpi: ${NCEXECS}
ifndef SOLPS4_MISSING
	cd modules/solps4-5; ${MAKE} SOLPS_MPI=yes SOLPS_OPENMP=yes links
endif
	cd modules/B2.5;     ${MAKE} ${OMP_OPTB} ${MPI_OPTS} ${B25_SERIAL}
	+cd modules/B2.5;    ${MAKEO} ${OMP_OPTB} ${MPI_OPTS} ALL

b25_all_mpi_openmp: b25_all_openmp_mpi

b25eirene: ${NCEXECS}
ifndef NO_CMAKE
	@-mkdir -p modules/Eirene/builds/couple_SOLPS-ITER.${TOOLCHAIN}
	+cd modules/Eirene/builds/couple_SOLPS-ITER.${TOOLCHAIN}; ${MAKEC} ${OPT_MPI} ${OPT_OPENMP} ${CPLOPTS} ${OPT_DBG}; ${MAKEO}
else
	+cd modules/Eirene; ${MAKEE} USE_B25=-DB25_EIRENE
endif
	cd modules/B2.5; ${MAKE}  USE_EIRENE=-DB25_EIRENE ${B25_SERIAL}
	+cd modules/B2.5; ${MAKEO} USE_EIRENE=-DB25_EIRENE

b25eirene_all: ${NCEXECS}
ifndef NO_CMAKE
	@-mkdir -p modules/Eirene/builds/couple_SOLPS-ITER.${TOOLCHAIN}
	+cd modules/Eirene/builds/couple_SOLPS-ITER.${TOOLCHAIN}; ${MAKEC} ${OPT_MPI} ${OPT_OPENMP} ${CPLOPTS} ${OPT_DBG}; ${MAKEO}
else
	+cd modules/Eirene;   ${MAKEE} USE_B25=-DB25_EIRENE
endif
ifndef SOLPS4_MISSING
	cd modules/solps4-5; ${MAKE}  links
endif
	cd modules/B2.5;     ${MAKE}  USE_EIRENE=-DB25_EIRENE ${B25_SERIAL}
	+cd modules/B2.5;    ${MAKEO} USE_EIRENE=-DB25_EIRENE ALL

b25eirene_nox: ${NCEXECS}
ifndef NO_CMAKE
	@-mkdir -p modules/Eirene/builds/couple_SOLPS-ITER.${TOOLCHAIN}
	+cd modules/Eirene/builds/couple_SOLPS-ITER.${TOOLCHAIN}; ${MAKEX} ${OPT_MPI} ${OPT_OPENMP} ${CPLOPTS} ${OPT_DBG}; ${MAKEO}
else
	+cd modules/Eirene; ${MAKEE} USE_B25=-DB25_EIRENE ${OPT_NOX}
endif
	cd modules/B2.5; ${MAKE}  USE_EIRENE=-DB25_EIRENE ${B25_SERIAL}
	+cd modules/B2.5; ${MAKEO} USE_EIRENE=-DB25_EIRENE NOPLOT

b25eirene_openmp: ${NCEXECS}
ifndef NO_CMAKE
	@-mkdir -p modules/Eirene/builds/couple_SOLPS-ITER.${TOOLSHORT}.openmp${EXT_DBG}
	+cd modules/Eirene/builds/couple_SOLPS-ITER.${TOOLSHORT}.openmp${EXT_DBG}; ${MAKEN} ${OPT_OPENMP} ${CPLOPTS} ${OPT_DBG}; ${MAKEO}
else
	+cd modules/Eirene; ${MAKEE} USE_B25=-DB25_EIRENE SOLPS_OPENMP=yes
endif
	cd modules/B2.5; ${MAKE}  USE_EIRENE=-DB25_EIRENE ${OMP_OPTB} ${B25_SERIAL}
	+cd modules/B2.5; ${MAKEO} USE_EIRENE=-DB25_EIRENE ${OMP_OPTB}

b25eirene_mpi: ${NCEXECS}
ifndef NO_CMAKE
	@-mkdir -p modules/Eirene/builds/couple_SOLPS-ITER.${TOOLSHORT}.mpi${EXT_DBG}
	+cd modules/Eirene/builds/couple_SOLPS-ITER.${TOOLSHORT}.mpi${EXT_DBG}; ${MAKEM} ${CPLOPTS} ${OPT_DBG}; ${MAKEO}
else
	+cd modules/Eirene; ${MAKEE} USE_B25=-DB25_EIRENE ${MPI_OPTS}
endif
	cd modules/B2.5; ${MAKE}  USE_EIRENE=-DB25_EIRENE ${MPI_OPTS} ${B25_SERIAL}
	+cd modules/B2.5; ${MAKEO} USE_EIRENE=-DB25_EIRENE ${MPI_OPTS}

b25eirene_openmp_mpi: ${NCEXECS}
ifndef NO_CMAKE
	@-mkdir -p modules/Eirene/builds/couple_SOLPS-ITER.${TOOLSHORT}.openmp.mpi${EXT_DBG}
	+cd modules/Eirene/builds/couple_SOLPS-ITER.${TOOLSHORT}.openmp.mpi${EXT_DBG}; ${MAKEP} ${CPLOPTS} ${OPT_DBG}; ${MAKEO}
else
	+cd modules/Eirene; ${MAKEE} USE_B25=-DB25_EIRENE ${MPI_OPTS} SOLPS_OPENMP=yes
endif
	cd modules/B2.5; ${MAKE}  USE_EIRENE=-DB25_EIRENE ${OMP_OPTB} ${MPI_OPTS} ${B25_SERIAL}
	+cd modules/B2.5; ${MAKEO} USE_EIRENE=-DB25_EIRENE ${OMP_OPTB} ${MPI_OPTS}

b25eirene_mpi_openmp: b25eirene_openmp_mpi

b25eirene_openmp_mpi_alt: ${NCEXECS}
ifndef NO_CMAKE
	@-mkdir -p modules/Eirene/builds/couple_SOLPS-ITER.${TOOLSHORT}.mpi${EXT_DBG}
	+cd modules/Eirene/builds/couple_SOLPS-ITER.${TOOLSHORT}.mpi${EXT_DBG}; ${MAKEM} ${CPLOPTS} ${OPT_DBG}; ${MAKEO}
else
	+cd modules/Eirene; ${MAKEE} USE_B25=-DB25_EIRENE ${MPI_OPTS}
endif
	cd modules/B2.5; ${MAKE}  USE_EIRENE=-DB25_EIRENE ${OMP_OPTB} ${MPI_OPTS} ${ALT_OPTS} ${B25_SERIAL}
	+cd modules/B2.5; ${MAKEO} USE_EIRENE=-DB25_EIRENE ${OMP_OPTB} ${MPI_OPTS} ${ALT_OPTS}

b25eirene_nox_openmp: ${NCEXECS}
ifndef NO_CMAKE
	@-mkdir -p modules/Eirene/builds/couple_SOLPS-ITER.${TOOLSHORT}.openmp${EXT_DBG}
	+cd modules/Eirene/builds/couple_SOLPS-ITER.${TOOLSHORT}.openmp${EXT_DBG}; ${MAKEZ} ${OPT_OPENMP} ${CPLOPTS} ${OPT_DBG}; ${MAKEO}
else
	+cd modules/Eirene; ${MAKEE} USE_B25=-DB25_EIRENE ${OPT_NOX} SOLPS_OPENMP=yes
endif
	cd modules/B2.5; ${MAKE}  USE_EIRENE=-DB25_EIRENE ${OMP_OPTB} ${B25_SERIAL}
	+cd modules/B2.5; ${MAKEO} USE_EIRENE=-DB25_EIRENE ${OMP_OPTB} NOPLOT

b25eirene_nox_mpi: ${NCEXECS}
ifndef NO_CMAKE
	@-mkdir -p modules/Eirene/builds/couple_SOLPS-ITER.${TOOLSHORT}.mpi${EXT_DBG}
	+cd modules/Eirene/builds/couple_SOLPS-ITER.${TOOLSHORT}.mpi${EXT_DBG}; ${MAKEY} ${CPLOPTS} ${OPT_DBG}; ${MAKEO}
else
	+cd modules/Eirene; ${MAKEE} USE_B25=-DB25_EIRENE ${MPI_OPTS} ${OPT_NOX}
endif
	cd modules/B2.5; ${MAKE}  USE_EIRENE=-DB25_EIRENE ${MPI_OPTS} ${B25_SERIAL}
	+cd modules/B2.5; ${MAKEO} USE_EIRENE=-DB25_EIRENE ${MPI_OPTS} NOPLOT

b25eirene_ig: ${NCEXECS}
	+cd modules/Eirene; ${MAKEE} USE_B25=-DB25_EIRENE    USE_IMPGYRO=-DUSE_IMPGYRO
	cd modules/B2.5;   ${MAKE}  USE_EIRENE=-DB25_EIRENE USE_IMPGYRO=-DUSE_IMPGYRO ${B25_SERIAL}
	+cd modules/B2.5;  ${MAKEO} USE_EIRENE=-DB25_EIRENE USE_IMPGYRO=-DUSE_IMPGYRO

b25eirene_all_openmp: ${NCEXECS}
ifndef NO_CMAKE
	@-mkdir -p modules/Eirene/builds/couple_SOLPS-ITER.${TOOLSHORT}.openmp${EXT_DBG}
	+cd modules/Eirene/builds/couple_SOLPS-ITER.${TOOLSHORT}.openmp${EXT_DBG}; ${MAKEN} ${OPT_OPENMP} ${CPLOPTS} ${OPT_DBG}; ${MAKEO}
else
	+cd modules/Eirene; ${MAKEE} USE_B25=-DB25_EIRENE SOLPS_OPENMP=yes
endif
ifndef SOLPS4_MISSING
	cd modules/solps4-5; ${MAKE}  SOLPS_OPENMP=yes links
endif
	cd modules/B2.5;     ${MAKE}  USE_EIRENE=-DB25_EIRENE ${OMP_OPTB} ${B25_SERIAL}
	+cd modules/B2.5;    ${MAKEO} USE_EIRENE=-DB25_EIRENE ${OMP_OPTB} ALL

b25eirene_all_mpi: ${NCEXECS}
ifndef NO_CMAKE
	@-mkdir -p modules/Eirene/builds/couple_SOLPS-ITER.${TOOLSHORT}.mpi${EXT_DBG}
	+cd modules/Eirene/builds/couple_SOLPS-ITER.${TOOLSHORT}.mpi${EXT_DBG}; ${MAKEM} ${CPLOPTS} ${OPT_DBG}; ${MAKEO}
else
	+cd modules/Eirene; ${MAKEE} USE_B25=-DB25_EIRENE ${MPI_OPTS}
endif
ifndef SOLPS4_MISSING
	cd modules/solps4-5; ${MAKE}  SOLPS_MPI=yes links
endif
	cd modules/B2.5;     ${MAKE}  USE_EIRENE=-DB25_EIRENE ${MPI_OPTS} ${B25_SERIAL}
	+cd modules/B2.5;    ${MAKEO} USE_EIRENE=-DB25_EIRENE ${MPI_OPTS} ALL

b25eirene_all_openmp_mpi: ${NCEXECS}
ifndef NO_CMAKE
	@-mkdir -p modules/Eirene/builds/couple_SOLPS-ITER.${TOOLSHORT}.openmp.mpi${EXT_DBG}
	+cd modules/Eirene/builds/couple_SOLPS-ITER.${TOOLSHORT}.openmp.mpi${EXT_DBG}; ${MAKEP} ${CPLOPTS} ${OPT_DBG}; ${MAKEO}
else
	+cd modules/Eirene; ${MAKEE} USE_B25=-DB25_EIRENE ${MPI_OPTS} SOLPS_OPENMP=yes
endif
ifndef SOLPS4_MISSING
	cd modules/solps4-5; ${MAKE}  SOLPS_MPI=yes SOLPS_OPENMP=yes links
endif
	cd modules/B2.5;     ${MAKE}  USE_EIRENE=-DB25_EIRENE ${OMP_OPTB} ${MPI_OPTS} ${B25_SERIAL}
	+cd modules/B2.5;    ${MAKEO} USE_EIRENE=-DB25_EIRENE ${OMP_OPTB} ${MPI_OPTS} ALL

b25eirene_all_mpi_openmp: b25eirene_all_openmp_mpi

b25eirene_nox_openmp_mpi: ${NCEXECS}
ifndef NO_CMAKE
	@-mkdir -p modules/Eirene/builds/couple_SOLPS-ITER.${TOOLSHORT}.openmp.mpi${EXT_DBG}
	+cd modules/Eirene/builds/couple_SOLPS-ITER.${TOOLSHORT}.openmp.mpi${EXT_DBG}; ${MAKEY} ${OPT_OPENMP} ${CPLOPTS} ${OPT_DBG}; ${MAKEO}
else
	+cd modules/Eirene; ${MAKEE} USE_B25=-DB25_EIRENE ${OPT_NOX} ${MPI_OPTS} SOLPS_OPENMP=yes
endif
	cd modules/B2.5; ${MAKE}  USE_EIRENE=-DB25_EIRENE ${OMP_OPTB} ${MPI_OPTS} ${B25_SERIAL}
	+cd modules/B2.5; ${MAKEO} USE_EIRENE=-DB25_EIRENE ${OMP_OPTB} ${MPI_OPTS} NOPLOT

b25eirene_nox_mpi_openmp: b25eirene_nox_openmp_mpi

b25eirene_nox_openmp_mpi_alt: ${NCEXECS}
ifndef NO_CMAKE
	@-mkdir -p modules/Eirene/builds/couple_SOLPS-ITER.${TOOLSHORT}.mpi${EXT_DBG}
	+cd modules/Eirene/builds/couple_SOLPS-ITER.${TOOLSHORT}.mpi${EXT_DBG}; ${MAKEY} ${CPLOPTS} ${OPT_DBG}; ${MAKEO}
else
	+cd modules/Eirene; ${MAKEE} USE_B25=-DB25_EIRENE ${MPI_OPTS} ${OPT_NOX}
endif
	cd modules/B2.5; ${MAKE}  USE_EIRENE=-DB25_EIRENE ${OMP_OPTB} ${MPI_OPTS} ${ALT_OPTS} ${B25_SERIAL}
	+cd modules/B2.5; ${MAKEO} USE_EIRENE=-DB25_EIRENE ${OMP_OPTB} ${MPI_OPTS} ${ALT_OPTS} NOPLOT

uinp: b25eirene carre
	+cd modules/Uinp; ${MAKEO}

uinp_nox: b25eirene_nox carre_nox
	+cd modules/Uinp; ${MAKEO}

uinp_openmp: b25eirene_openmp carre
	+cd modules/Uinp; ${MAKEO} ${OMP_OPTB}

uinp_mpi: b25eirene_mpi carre
	+cd modules/Uinp; ${MAKEO} ${MPI_OPTS}

uinp_openmp_mpi: b25eirene_openmp_mpi carre
	+cd modules/Uinp; ${MAKEO} ${OMP_OPTB} ${MPI_OPTS}

uinp_mpi_openmp: uinp_openmp_mpi

uinp_nox_openmp: b25eirene_nox_openmp carre_nox
	+cd modules/Uinp; ${MAKEO} ${OMP_OPTB}

uinp_openmp_nox: uinp_nox_openmp

uinp_nox_mpi: b25eirene_nox_mpi carre_nox
	+cd modules/Uinp; ${MAKEO} ${MPI_OPTS}

uinp_mpi_nox: uinp_nox_mpi

uinp_nox_openmp_mpi: b25eirene_nox_openmp_mpi carre_nox
	+cd modules/Uinp; ${MAKEO} ${OMP_OPTB} ${MPI_OPTS}

uinp_nox_mpi_openmp: uinp_nox_openmp_mpi

uinp_mpi_openmp_nox: uinp_nox_openmp_mpi

uinp_openmp_mpi_nox: uinp_nox_openmp_mpi

triang:
	cd modules/Triang; ${MAKE} -j1

triang_mpi:
	cd modules/Triang; ${MAKE} -j1 ${MPI_OPTS}

triang_nox:
	cd modules/Triang; ${MAKE} ${OPT_NOX} mods
	cd modules/Triang; ${MAKE} -j1 ${OPT_NOX}

triang_nox_mpi:
	cd modules/Triang; ${MAKE} ${MPI_OPTS} ${OPT_NOX} mods
	cd modules/Triang; ${MAKE} -j1 ${MPI_OPTS} ${OPT_NOX}

ifndef NO_MOTIF
amds: b25eirene
	+cd modules/amds; ${MAKEO}

amds_mpi: b25eirene_mpi
	+cd modules/amds; ${MAKEO} ${MPI_OPTS}

amds_openmp: b25eirene_openmp
	+cd modules/amds; ${MAKEO} ${OMP_OPTB}

amds_openmp_mpi: b25eirene_openmp_mpi
	+cd modules/amds; ${MAKEO} ${OMP_OPTB} ${MPI_OPTS}
else
amds:
amds_mpi:
amds_openmp:
amds_openmp_mpi:
	$(warning AMDS will not be compiled because Motif library file is not installed.)
endif

fxdr: sonnet-light
	+cd modules/fxdr; ${MAKEO}

sonnet-light:
	@-mkdir -p ${SOLPSLIB}
	cd modules/Sonnet-light; ${MAKE} all INSTALL_USERAREA=${SOLPSLIB}

nc2text: nc2text_simple

nc2text_simple:
	@-mkdir -p ${SOLPSTOP}/scripts/${TOOLCHAIN}
	cd modules/B2.5; ${MAKE} nc2text

nc_reduce:
	@-mkdir -p ${SOLPSTOP}/scripts/${TOOLCHAIN}
	cd modules/B2.5; ${MAKE} nc_reduce

# File-path rules matching B2.5's NCODIR.  These are the real targets that
# b25*/b25eirene* depend on via NCEXECS, ensuring a single build per invocation.
ifdef LD_NETCDF
${NC_EXE_DIR}/nc_reduce.exe:
	@-mkdir -p ${NC_EXE_DIR}
	cd modules/B2.5; ${MAKE} nc_reduce

# nc2text_simple shares the same B2.5 OBNDIR (standalone.*) as nc_reduce.
# Serialize via order-only prerequisite to prevent a parallel race on that directory.
${NC_EXE_DIR}/nc2text_simple.exe: | ${NC_EXE_DIR}/nc_reduce.exe
	@-mkdir -p ${NC_EXE_DIR}
	cd modules/B2.5; ${MAKE} nc2text_simple

# Debug-mode NC executables: real-file targets pre-built before b25*_debug /
# solps*_debug sub-makes start (see b25%_debug / solps%_debug rules).
# Building them here (outer make, no SOLPS_DEBUG) keeps the debug and non-debug
# B2.5 utility objects in separate directories, avoiding any parallel race.
${DEBUG_NC_EXE_DIR}/nc_reduce.exe:
	@-mkdir -p ${DEBUG_NC_EXE_DIR}
	cd modules/B2.5; ${MAKE} nc_reduce SOLPS_DEBUG=yes

${DEBUG_NC_EXE_DIR}/nc2text_simple.exe: | ${DEBUG_NC_EXE_DIR}/nc_reduce.exe
	@-mkdir -p ${DEBUG_NC_EXE_DIR}
	cd modules/B2.5; ${MAKE} nc2text_simple SOLPS_DEBUG=yes
endif

ifndef SOLPS4_MISSING
b2sxdr: b25eirene sonnet-light
	cd modules/solps4-5; ${MAKE} links
	cd modules/solps4-5; ${MAKE} tags
	cd modules/solps4-5; ${MAKE} listobj
	cd modules/solps4-5; ${MAKE} depend
	cd modules/solps4-5; ${MAKE}
endif

manual:
ifndef NO_MANUAL
ifeq ($(shell [ -e ${SOLPSTOP}/doc/solps/b2cdci.F ] && echo yes || echo no ),no)
	cd doc/solps; ${MAKE} complete
else
	cd doc/solps; ${MAKE}
endif
	cd modules/Eirene/Manual; latexmk -f -pdfdvi eirene.tex
else
	$(warning SOLPS-ITER and Eirene manuals will not be produced because NO_MANUAL switch is activated.)
endif

# prereqs runs all preliminary, non-parallel-safe steps once in order.
# Call this before a large parallel build (e.g. `make prereqs && make -j32 all ...`)
# to ensure local stubs, version headers, LISTOBJ files, and dependency files
# are all generated once rather than redundantly inside each parallel sub-make.
prereqs:
	${MAKE} local
	${MAKE} VERSION
	${MAKE} tags
	${MAKE} listobj
	${MAKE} depend

prereqs_debug:
	${MAKE} local
	${MAKE} VERSION
	${MAKE} tags
	${MAKE} listobj SOLPS_DEBUG=yes
	${MAKE} depend SOLPS_DEBUG=yes

# Targeted variants for nox (no-X11) builds, used by CI scripts.
prereqs_nox:
	${MAKE} local
	${MAKE} VERSION_nox
	${MAKE} tags
	${MAKE} listobj_nox
	${MAKE} depend_nox

prereqs_nox_debug:
	${MAKE} local
	${MAKE} VERSION_nox
	${MAKE} tags
	${MAKE} listobj_nox SOLPS_DEBUG=yes
	${MAKE} depend_nox SOLPS_DEBUG=yes

local:
	cd modules/Eirene;   ${MAKEF} local links
	cd modules/B2.5;     ${MAKE} local
ifndef SOLPS4_MISSING
	cd modules/solps4-5; ${MAKE} local
endif

tags:
	cd modules/Carre2;         ${MAKE} tags
	cd modules/Eirene;         ${MAKEF} tags
	cd modules/B2.5;           ${MAKE} tags
	cd modules/Uinp;           ${MAKE} tags
	cd modules/Triang;         ${MAKE} tags
	cd modules/DivGeo;         ${MAKE} tags
	cd modules/DivGeo/convert; ${MAKE} tags
	cd modules/DivGeo/equtrn;  ${MAKE} tags
#	cd modules/solps4-5;       ${MAKE} tags
ifndef SOLPS4_MISSING
	rm -f TAGS ; ${MAKETAGS} TAGS modules/Carre2/src90/*/*.[Ff]90 modules/Carre2/src90/include/*.* modules/Eirene/src.local/*.[Ff] modules/Eirene/src/*/*.[Ff] modules/Eirene/src/interfaces/couple_SOLPS_WG/*.[Ff] modules/Eirene/src/user-routines/user_iter/*.[Ff] modules/Eirene/src/geometry/time-routines/*.[Ff] modules/Eirene/src/*/*.[Ff]90 modules/Eirene/src/interfaces/couple_SOLPS_WG/*.[Ff]90 modules/B2.5/src.local/*.F modules/B2.5/src/*/*.F modules/B2.5/src/*/*/*.F modules/B2.5/src/*/*.F90 modules/B2.5/src/*/*/*.F90 modules/B2.5/src/*/*.[Hh] modules/B2.5/src/common/*.* modules/B2.5/src/common/COUPLE/*.F modules/B2.5/src/documentation/*.xml modules/B2.5/src/documentation/*.py modules/Uinp/src/*.F modules/Uinp/src/*.inc modules/Uinp/src/*.h modules/Triang/src/*/*.f modules/DivGeo/equtrn/src/*.f modules/DivGeo/equtrn/src/*.f90 modules/DivGeo/equtrn/src/*.inc modules/DivGeo/convert/src/*.f modules/DivGeo/src/*.[ch] modules/DivGeo/dg.dgc modules/amds/src/*.[ch] modules/solps4-5/src/*.F scripts/nc2text_simple/*.F90 doc/solps/*.tex doc/AFN_BCs_documentation/LaTeX_source_code/*.tex modules/Eirene/Manual/eirene.tex modules/Eirene/Manual/tex/*.tex || touch TAGS
else
	rm -f TAGS ; ${MAKETAGS} TAGS modules/Carre2/src90/*/*.[Ff]90 modules/Carre2/src90/include/*.* modules/Eirene/src.local/*.[Ff] modules/Eirene/src/*/*.[Ff] modules/Eirene/src/interfaces/couple_SOLPS_WG/*.[Ff] modules/Eirene/src/user-routines/user_iter/*.[Ff] modules/Eirene/src/geometry/time-routines/*.[Ff] modules/Eirene/src/*/*.[Ff]90 modules/Eirene/src/interfaces/couple_SOLPS_WG/*.[Ff]90 modules/B2.5/src.local/*.F modules/B2.5/src/*/*.F modules/B2.5/src/*/*/*.F modules/B2.5/src/*/*.F90 modules/B2.5/src/*/*/*.F90 modules/B2.5/src/*/*.[Hh] modules/B2.5/src/common/*.* modules/B2.5/src/common/COUPLE/*.F modules/B2.5/src/documentation/*.xml modules/B2.5/src/documentation/*.py modules/Uinp/src/*.F modules/Uinp/src/*.inc modules/Uinp/src/*.h modules/Triang/src/*/*.f modules/DivGeo/equtrn/src/*.f modules/DivGeo/equtrn/src/*.f90 modules/DivGeo/equtrn/src/*.inc modules/DivGeo/convert/src/*.f modules/DivGeo/src/*.[ch] modules/DivGeo/dg.dgc modules/amds/src/*.[ch] scripts/nc2text_simple/*.F90 doc/solps/*.tex doc/AFN_BCs_documentation/LaTeX_source_code/*.tex modules/Eirene/Manual/eirene.tex modules/Eirene/Manual/tex/*.tex || touch TAGS
endif

listobj:
	cd modules/Carre2;         ${MAKE} listobj
	cd modules/Eirene;         ${MAKEF} listobj
	cd modules/B2.5;           ${MAKE} listobj
	cd modules/B2.5;           ${MAKE} listobj TGT=yes
	cd modules/B2.5;           ${MAKE} listobj ADJ=yes
	cd modules/B2.5;           ${MAKE} listobj HESS_TGT=yes
	cd modules/Uinp;           ${MAKE} listobj
	cd modules/Triang;         ${MAKE} listobj
	cd modules/DivGeo;         ${MAKE} listobj
	cd modules/Eirene;         ${MAKEF} listobj USE_B25=-DB25_EIRENE
	cd modules/B2.5;           ${MAKE} listobj USE_EIRENE=-DB25_EIRENE
ifeq (,$(findstring ifx,${FC}))
	cd modules/Eirene;         ${MAKEF} listobj ${OMP_OPTE}
	cd modules/B2.5;           ${MAKE} listobj ${OMP_OPTB}
	cd modules/Uinp;           ${MAKE} listobj ${OMP_OPTB}
	cd modules/Eirene;         ${MAKEF} listobj USE_B25=-DB25_EIRENE ${OMP_OPTE}
	cd modules/B2.5;           ${MAKE} listobj USE_EIRENE=-DB25_EIRENE ${OMP_OPTB}
endif
ifndef NO_MPI
	cd modules/Eirene;         ${MAKEF} listobj ${MPI_OPTS}
	cd modules/B2.5;           ${MAKE} listobj ${MPI_OPTS}
	cd modules/Uinp;           ${MAKE} listobj ${MPI_OPTS}
	cd modules/Eirene;         ${MAKEF} listobj USE_B25=-DB25_EIRENE ${MPI_OPTS}
	cd modules/B2.5;           ${MAKE} listobj USE_EIRENE=-DB25_EIRENE ${MPI_OPTS}
ifeq (,$(findstring ifx,${FC}))
	cd modules/Eirene;         ${MAKEF} listobj ${OMP_OPTE} ${MPI_OPTS}
	cd modules/B2.5;           ${MAKE} listobj ${OMP_OPTB} ${MPI_OPTS}
	cd modules/Uinp;           ${MAKE} listobj ${OMP_OPTB} ${MPI_OPTS}
	cd modules/Eirene;         ${MAKEF} listobj USE_B25=-DB25_EIRENE ${OMP_OPTE} ${MPI_OPTS}
	cd modules/B2.5;           ${MAKE} listobj USE_EIRENE=-DB25_EIRENE ${OMP_OPTB} ${MPI_OPTS}
	cd modules/B2.5;           ${MAKE} listobj USE_EIRENE=-DB25_EIRENE ${OMP_OPTB} ${MPI_OPTS} ${ALT_OPTS}
endif
	cd modules/Eirene;         ${MAKEF} listobj USE_B25=-DB25_EIRENE USE_IMPGYRO=-DUSE_IMPGYRO
	cd modules/B2.5;           ${MAKE} listobj USE_EIRENE=-DB25_EIRENE USE_IMPGYRO=-DUSE_IMPGYRO
endif
#	cd modules/solps4-5;       ${MAKE} listobj

listobj_nox:
	cd modules/Carre2;         ${MAKE} listobj NCARG_ROOT="" LD_NCARG=""
	cd modules/Eirene;         ${MAKEF} listobj ${OPT_NOX}
	cd modules/B2.5;           ${MAKE} listobj ${OPT_NOX}
	cd modules/Triang;         ${MAKE} listobj ${OPT_NOX}
	cd modules/Uinp;           ${MAKE} listobj
	cd modules/B2.5;           ${MAKE} listobj TGT=yes
	cd modules/B2.5;           ${MAKE} listobj ADJ=yes
	cd modules/B2.5;           ${MAKE} listobj HESS_TGT=yes
	cd modules/Eirene;         ${MAKEF} listobj USE_B25=-DB25_EIRENE ${OPT_NOX}
	cd modules/B2.5;           ${MAKE} listobj USE_EIRENE=-DB25_EIRENE ${OPT_NOX}
ifeq (,$(findstring ifx,${FC}))
	cd modules/Eirene;         ${MAKEF} listobj ${OMP_OPTE} ${OPT_NOX}
	cd modules/B2.5;           ${MAKE} listobj ${OMP_OPTB} ${OPT_NOX}
	cd modules/Uinp;           ${MAKE} listobj ${OMP_OPTB}
	cd modules/Eirene;         ${MAKEF} listobj USE_B25=-DB25_EIRENE ${OMP_OPTE} ${OPT_NOX}
	cd modules/B2.5;           ${MAKE} listobj USE_EIRENE=-DB25_EIRENE ${OMP_OPTB} ${OPT_NOX}
endif
ifndef NO_MPI
	cd modules/Eirene;         ${MAKEF} listobj ${MPI_OPTS} ${OPT_NOX}
	cd modules/B2.5;           ${MAKE} listobj ${MPI_OPTS} ${OPT_NOX}
	cd modules/Uinp;           ${MAKE} listobj ${MPI_OPTS}
	cd modules/Eirene;         ${MAKEF} listobj USE_B25=-DB25_EIRENE ${MPI_OPTS} ${OPT_NOX}
	cd modules/B2.5;           ${MAKE} listobj USE_EIRENE=-DB25_EIRENE ${MPI_OPTS} ${OPT_NOX}
ifeq (,$(findstring ifx,${FC}))
	cd modules/Eirene;         ${MAKEF} listobj ${OMP_OPTE} ${MPI_OPTS} ${OPT_NOX}
	cd modules/B2.5;           ${MAKE} listobj ${OMP_OPTB} ${MPI_OPTS} ${OPT_NOX}
	cd modules/Uinp;           ${MAKE} listobj ${OMP_OPTB} ${MPI_OPTS}
	cd modules/Eirene;         ${MAKEF} listobj USE_B25=-DB25_EIRENE ${OMP_OPTE} ${MPI_OPTS} ${OPT_NOX}
	cd modules/B2.5;           ${MAKE} listobj USE_EIRENE=-DB25_EIRENE ${OMP_OPTB} ${MPI_OPTS} ${OPT_NOX}
endif
	cd modules/Eirene;         ${MAKEF} listobj USE_B25=-DB25_EIRENE USE_IMPGYRO=-DUSE_IMPGYRO ${OPT_NOX}
	cd modules/B2.5;           ${MAKE} listobj USE_EIRENE=-DB25_EIRENE USE_IMPGYRO=-DUSE_IMPGYRO ${OPT_NOX}
endif
#	cd modules/solps4-5;       ${MAKE} listobj

depend:
	cd modules/Carre2;         ${MAKE} depend
	cd modules/Eirene;         ${MAKEF} depend
	cd modules/B2.5;           ${MAKE} depend
	cd modules/Uinp;           ${MAKE} depend
	cd modules/Triang;         ${MAKE} depend
	cd modules/DivGeo/equtrn;  ${MAKE} depend
	cd modules/Eirene;         ${MAKEF} depend USE_B25=-DB25_EIRENE
	cd modules/B2.5;           ${MAKE} depend USE_EIRENE=-DB25_EIRENE
ifeq (,$(findstring ifx,${FC}))
	cd modules/Eirene;         ${MAKEF} depend ${OMP_OPTE}
	cd modules/B2.5;           ${MAKE} depend ${OMP_OPTB}
	cd modules/Uinp;           ${MAKE} depend ${OMP_OPTB}
	cd modules/Eirene;         ${MAKEF} depend USE_B25=-DB25_EIRENE ${OMP_OPTE}
	cd modules/B2.5;	   ${MAKE} depend USE_EIRENE=-DB25_EIRENE ${OMP_OPTB}
endif
ifndef NO_MOTIF
	cd modules/DivGeo;         ${MAKE} depend
	cd modules/amds;           ${MAKE} depend
endif
ifndef NO_MPI
	cd modules/Eirene;         ${MAKEF} depend ${MPI_OPTS}
	cd modules/B2.5;           ${MAKE} depend ${MPI_OPTS}
	cd modules/Uinp;           ${MAKE} depend ${MPI_OPTS}
	cd modules/Eirene;         ${MAKEF} depend USE_B25=-DB25_EIRENE ${MPI_OPTS}
	cd modules/B2.5;           ${MAKE} depend USE_EIRENE=-DB25_EIRENE ${MPI_OPTS}
ifeq (,$(findstring ifx,${FC}))
	cd modules/Eirene;         ${MAKEF} depend ${OMP_OPTE} ${MPI_OPTS}
	cd modules/B2.5;	   ${MAKE} depend ${OMP_OPTB} ${MPI_OPTS}
	cd modules/Uinp;           ${MAKE} depend ${OMP_OPTB} ${MPI_OPTS}
	cd modules/Eirene;         ${MAKEF} depend USE_B25=-DB25_EIRENE ${OMP_OPTE} ${MPI_OPTS}
	cd modules/B2.5;	   ${MAKE} depend USE_EIRENE=-DB25_EIRENE ${OMP_OPTB} ${MPI_OPTS}
	cd modules/B2.5;           ${MAKE} depend USE_EIRENE=-DB25_EIRENE ${OMP_OPTB} ${MPI_OPTS} ${ALT_OPTS}
endif
	cd modules/Eirene;         ${MAKEF} depend USE_B25=-DB25_EIRENE USE_IMPGYRO=-DUSE_IMPGYRO
	cd modules/B2.5;           ${MAKE} depend USE_EIRENE=-DB25_EIRENE USE_IMPGYRO=-DUSE_IMPGYRO
endif
#	cd modules/solps4-5;       ${MAKE} depend
ifeq (${TAO_PRESENT},1)
# The following dependency builds must be done last as they change the filelist
	cd modules/B2.5;           ${MAKE} depend TGT=yes TAO=yes
	cd modules/B2.5;           ${MAKE} depend ADJ=yes TAO=yes
	cd modules/B2.5;           ${MAKE} depend HESS_TGT=yes TAO=yes
else
	cd modules/B2.5;           ${MAKE} depend TGT=yes
	cd modules/B2.5;           ${MAKE} depend ADJ=yes
	cd modules/B2.5;           ${MAKE} depend HESS_TGT=yes
endif

depend_nox:
	cd modules/Carre2;         ${MAKE} depend NCARG_ROOT="" LD_NCARG=""
	cd modules/Eirene;         ${MAKEF} depend ${OPT_NOX}
	cd modules/B2.5;           ${MAKE} depend ${OPT_NOX}
	cd modules/Triang;         ${MAKE} depend ${OPT_NOX}
	cd modules/Uinp;           ${MAKE} depend
	cd modules/DivGeo/equtrn;  ${MAKE} depend
	cd modules/Eirene;         ${MAKEF} depend USE_B25=-DB25_EIRENE ${OPT_NOX}
	cd modules/B2.5;           ${MAKE} depend USE_EIRENE=-DB25_EIRENE ${OPT_NOX}
ifeq (,$(findstring ifx,${FC}))
	cd modules/Eirene;         ${MAKEF} depend ${OMP_OPTE} ${OPT_NOX}
	cd modules/B2.5;           ${MAKE} depend ${OMP_OPTB} ${OPT_NOX}
	cd modules/Uinp;           ${MAKE} depend ${OMP_OPTB}
	cd modules/Eirene;         ${MAKEF} depend USE_B25=-DB25_EIRENE ${OMP_OPTE} ${OPT_NOX}
	cd modules/B2.5;           ${MAKE} depend USE_EIRENE=-DB25_EIRENE ${OMP_OPTB} ${OPT_NOX}
endif
ifndef NO_MPI
	cd modules/Eirene;         ${MAKEF} depend ${MPI_OPTS} ${OPT_NOX}
	cd modules/B2.5;           ${MAKE} depend ${MPI_OPTS} ${OPT_NOX}
	cd modules/Uinp;           ${MAKE} depend ${MPI_OPTS}
	cd modules/Eirene;         ${MAKEF} depend USE_B25=-DB25_EIRENE ${MPI_OPTS} ${OPT_NOX}
	cd modules/B2.5;           ${MAKE} depend USE_EIRENE=-DB25_EIRENE ${MPI_OPTS} ${OPT_NOX}
ifeq (,$(findstring ifx,${FC}))
	cd modules/Eirene;         ${MAKEF} depend ${OMP_OPTE} ${MPI_OPTS} ${OPT_NOX}
	cd modules/B2.5;           ${MAKE} depend ${OMP_OPTB} ${MPI_OPTS} ${OPT_NOX}
	cd modules/Uinp;           ${MAKE} depend ${OMP_OPTB} ${MPI_OPTS}
	cd modules/Eirene;         ${MAKEF} depend USE_B25=-DB25_EIRENE ${OMP_OPTE} ${MPI_OPTS} ${OPT_NOX}
	cd modules/B2.5;           ${MAKE} depend USE_EIRENE=-DB25_EIRENE ${OMP_OPTB} ${MPI_OPTS} ${OPT_NOX}
endif
	cd modules/Eirene;         ${MAKEF} depend USE_B25=-DB25_EIRENE USE_IMPGYRO=-DUSE_IMPGYRO ${OPT_NOX}
	cd modules/B2.5;           ${MAKE} depend USE_EIRENE=-DB25_EIRENE USE_IMPGYRO=-DUSE_IMPGYRO ${OPT_NOX}
endif
ifeq (${TAO_PRESENT},1)
# The following dependency builds must be done last as they change the filelist
	cd modules/B2.5;           ${MAKE} depend TGT=yes TAO=yes
	cd modules/B2.5;           ${MAKE} depend ADJ=yes TAO=yes
	cd modules/B2.5;           ${MAKE} depend HESS_TGT=yes TAO=yes
else
	cd modules/B2.5;           ${MAKE} depend TGT=yes
	cd modules/B2.5;           ${MAKE} depend ADJ=yes
	cd modules/B2.5;           ${MAKE} depend HESS_TGT=yes
endif

VERSION:
	cd modules/B2.5;   ${MAKE} VERSION
	cd modules/Eirene; ${MAKEF} VERSION
	cd modules/Carre2; ${MAKE} VERSION
	cd modules/DivGeo; ${MAKE} VERSION
	cd modules/Uinp;   ${MAKE} VERSION

VERSION_nox:
	cd modules/B2.5;          ${MAKE} VERSION
	cd modules/Eirene;        ${MAKEF} VERSION
	cd modules/Carre2;        ${MAKE} VERSION
	cd modules/DivGeo/equtrn; ${MAKE} VERSION
	cd modules/Uinp;          ${MAKE} VERSION

${SOLPSTOP}/modules/Eirene/builds/binRelease/mpi_version.mk: ${MAKES}
	@mkdir -p ${SOLPSTOP}/modules/Eirene/builds/binRelease
ifdef NO_MPI
	echo 'MPI_VERSION=0' > ${SOLPSTOP}/modules/Eirene/builds/binRelease/mpi_version.mk
else
	printf "use mpi\ninteger OPEN_MPI\nWRITE(*,fmt='(A12,I1)') 'MPI_VERSION=', MPI_VERSION\nWRITE(*,fmt='(A9)') 'MPI_MOD=1'\nif (OPEN_MPI.ne.0) WRITE(*,fmt='(A10)') 'OPEN_MPI=1'\nEND\n" > ${SOLPSTOP}/modules/Eirene/builds/binRelease/mpi_version.f90
	( ${MPI_FC} ${FCOPTS} ${FCVOPTS} ${INCLUDE} -o ${SOLPSTOP}/modules/Eirene/builds/binRelease/mpi_version ${SOLPSTOP}/modules/Eirene/builds/binRelease/mpi_version.f90 ${LD_MPI} && ( ${SOLPSTOP}/modules/Eirene/builds/binRelease/mpi_version | tail -n3 ) || \
	( printf "include 'mpif.h'\nWRITE(*,fmt='(A12,I1)') 'MPI_VERSION=', MPI_VERSION\nWRITE(*,fmt='(A9)') 'MPI_MOD=0'\nEND\n" > ${SOLPSTOP}/modules/Eirene/builds/binRelease/mpi_version.f90 ; \
	( ${MPI_FC} ${FCOPTS} ${FCVOPTS} ${INCLUDE} -o ${SOLPSTOP}/modules/Eirene/builds/binRelease/mpi_version ${SOLPSTOP}/modules/Eirene/builds/binRelease/mpi_version.f90 ${LD_MPI} && ( ${SOLPSTOP}/modules/Eirene/builds/binRelease/mpi_version | tail -n2 ) || ( echo MPI_VERSION=0 ) ) ) ) > ${SOLPSTOP}/modules/Eirene/builds/binRelease/mpi_version.mk 2> /dev/null
endif


# Debug targets
#--------------

debug: solps_debug

# b25* and b25eirene* debug targets: pre-build both debug and non-debug NC
# executables as real-file prerequisites before launching any sub-make.  The
# outer make (no SOLPS_DEBUG) builds them in separate OBNDIR directories, so
# there is no parallel race.  The sub-makes (SOLPS_DEBUG=yes) then derive
# NC_EXE_DIR = scripts/${TOOLSHORT} (no EXT_DBG suffix) and find the non-debug
# NCEXECS files already present, skipping the nc_reduce/nc2text_simple build.
b25%_debug: ${DEBUG_NCEXECS} ${NCEXECS}
	${MAKE} $(@:%_debug=%) SOLPS_DEBUG=yes

# solps* debug targets (e.g. solps_nox_debug) spawn a sub-make that independently
# re-derives NCEXECS; apply the same real-file prerequisites as b25%_debug.
solps%_debug: ${DEBUG_NCEXECS} ${NCEXECS}
	${MAKE} $(@:%_debug=%) SOLPS_DEBUG=yes

%_debug:
	${MAKE} $(@:%_debug=%) SOLPS_DEBUG=yes


# CI build tests
#---------------

# Dependencies are not duplicated across build targets

nox_build: clean_build listobj_nox depend_nox divgeo_nox b25eirene_nox carre_nox uinp_nox triang_nox

nox_build_mpi: clean_build_mpi listobj_nox depend_nox divgeo_nox b25eirene_nox_mpi uinp_nox_mpi

nox_build_openmp: clean_build_openmp listobj_nox depend_nox b25eirene_nox_openmp uinp_nox_openmp

nox_build_openmp_mpi: clean_build_openmp_mpi listobj_nox depend_nox b25eirene_nox_openmp_mpi uinp_nox_openmp_mpi

nox_build_mpi_openmp: nox_build_openmp_mpi

# Clean targets
#--------------

clean: clean_solps
	$(RM) .deduped.stamp

clean_solps: clean_carre clean_divgeo clean_b25eirene clean_uinp clean_triang clean_manual clean_amds

clean_solps_nox: clean_nox

clean_solps_mpi: clean_carre clean_divgeo clean_b25eirene_mpi clean_uinp_mpi clean_triang_mpi clean_manual clean_amds

clean_solps_openmp: clean_carre clean_divgeo clean_b25eirene_openmp clean_uinp_openmp clean_triang clean_manual clean_amds

clean_solps_openmp_mpi: clean_carre clean_divgeo clean_b25eirene_openmp_mpi clean_uinp_openmp_mpi clean_triang_mpi clean_manual clean_amds

clean_solps_mpi_openmp: clean_solps_openmp_mpi

clean_solps_openmp_mpi_alt: clean_solps_openmp_mpi clean_b25eirene_openmp_mpi_alt

clean_nox_openmp_mpi_alt: clean_nox_openmp_mpi clean_b25eirene_nox_openmp_mpi_alt

clean_all_openmp_mpi_alt: clean_all_openmp_mpi clean_b25eirene_openmp_mpi_alt

clean_all_nox_openmp_mpi_alt: clean_all_nox_openmp_mpi clean_b25eirene_nox_openmp_mpi_alt

clean_build: clean_carre clean_b25eirene clean_uinp clean_triang_nox

clean_build_mpi: clean_b25eirene_mpi clean_uinp_mpi

clean_build_openmp: clean_b25eirene_openmp clean_uinp_openmp

clean_build_openmp_mpi: clean_b25eirene_openmp_mpi clean_uinp_openmp_mpi

clean_build_mpi_openmp: clean_build_openmp_mpi

clean_nox: clean_carre_nox clean_divgeo_nox clean_b25eirene_nox clean_uinp clean_triang_nox clean_manual

clean_mpi: clean_carre clean_divgeo clean_b25eirene_mpi clean_uinp_mpi clean_triang_mpi clean_manual clean_amds

clean_nox_mpi: clean_carre_nox clean_divgeo_nox clean_b25eirene_nox_mpi clean_uinp_mpi clean_triang_nox_mpi clean_manual

clean_openmp: clean_carre clean_divgeo clean_b25eirene_openmp clean_uinp_openmp clean_triang clean_manual clean_amds

clean_nox_openmp: clean_carre_nox clean_divgeo_nox clean_b25eirene_nox_openmp clean_uinp_openmp clean_triang_nox clean_manual

clean_openmp_mpi: clean_carre clean_divgeo clean_b25eirene_openmp_mpi clean_uinp_openmp_mpi clean_triang_mpi clean_manual clean_amds

clean_nox_openmp_mpi: clean_carre_nox clean_divgeo_nox clean_b25eirene_nox_openmp_mpi clean_uinp_openmp_mpi clean_triang_nox_mpi clean_manual

clean_mpi_openmp: clean_openmp_mpi

clean_nox_mpi_openmp: clean_nox_openmp_mpi

clean_all: clean_carre clean_divgeo clean_b25 clean_eirene clean_b25eirene clean_uinp clean_triang clean_manual clean_amds

clean_all_nox: clean_carre_nox clean_divgeo_nox clean_b25_nox clean_eirene_nox clean_b25eirene_nox clean_uinp clean_triang_nox clean_manual

clean_all_mpi: clean_carre clean_divgeo clean_b25_mpi clean_eirene_mpi clean_b25eirene_mpi clean_uinp_mpi clean_triang_mpi clean_manual clean_amds

clean_all_nox_mpi: clean_carre_nox clean_divgeo_nox clean_b25_nox_mpi clean_eirene_nox_mpi clean_b25eirene_nox_mpi clean_uinp_mpi clean_triang_nox_mpi clean_manual

clean_all_mpi_nox: clean_all_nox_mpi

clean_all_openmp: clean_carre clean_divgeo clean_b25_openmp clean_eirene_openmp clean_b25eirene_openmp clean_uinp_openmp clean_triang clean_manual clean_amds

clean_all_nox_openmp: clean_carre_nox clean_divgeo_nox clean_b25_nox_openmp clean_eirene_nox_openmp clean_b25eirene_nox_openmp clean_uinp_openmp clean_triang_nox clean_manual

clean_all_openmp_nox: clean_all_nox_openmp

clean_all_openmp_mpi: clean_carre clean_divgeo clean_b25_openmp_mpi clean_eirene_openmp_mpi clean_b25eirene_openmp_mpi clean_uinp_openmp_mpi clean_triang_mpi clean_manual clean_amds

clean_all_nox_openmp_mpi: clean_carre_nox clean_divgeo_nox clean_b25_nox_openmp_mpi clean_eirene_nox_openmp_mpi clean_b25eirene_nox_openmp_mpi clean_uinp_openmp_mpi clean_triang_nox_mpi clean_manual

clean_all_mpi_openmp: clean_all_openmp_mpi

clean_all_nox_mpi_openmp: clean_all_nox_openmp_mpi

clean_all_openmp_mpi_nox: clean_all_nox_openmp_mpi

clean_all_mpi_openmp_nox: clean_all_nox_openmp_mpi

clean_carre:
	cd modules/Carre2; ${MAKE} clean

clean_carre_nox:
	cd modules/Carre2; ${MAKE} clean NCARG_ROOT="" LD_NCARG=""

clean_divgeo:
	cd modules/DivGeo;         ${MAKE} clean
	cd modules/DivGeo/equtrn;  ${MAKE} clean
	cd modules/DivGeo/convert; ${MAKE} clean

clean_divgeo_nox:
	cd modules/DivGeo/equtrn;  ${MAKE} clean
	cd modules/DivGeo/convert; ${MAKE} clean

clean_eirene:
	cd modules/Eirene; ${MAKEF} clean

clean_eirene_nox:
	cd modules/Eirene; ${MAKEF} clean ${OPT_NOX}

clean_eirene_mpi:
	cd modules/Eirene; ${MAKEF} clean ${MPI_OPTS}

clean_eirene_nox_mpi:
	cd modules/Eirene; ${MAKEF} clean ${MPI_OPTS} ${OPT_NOX}

clean_eirene_openmp:
	cd modules/Eirene; ${MAKEF} clean ${OMP_OPTE}

clean_eirene_nox_openmp:
	cd modules/Eirene; ${MAKEF} clean ${OMP_OPTE} ${OPT_NOX}

clean_eirene_openmp_mpi:
	cd modules/Eirene; ${MAKEF} clean ${OMP_OPTE} ${MPI_OPTS}

clean_eirene_nox_openmp_mpi:
	cd modules/Eirene; ${MAKEF} clean ${OMP_OPTE} ${MPI_OPTS} ${OPT_NOX}

clean_eirene_mpi_openmp: clean_eirene_openmp_mpi

clean_eirene_nox_mpi_openmp: clean_eirene_nox_openmp_mpi

clean_b25:
	cd modules/B2.5; ${MAKE} clean

clean_b25_adj:
	cd modules/B2.5; ${MAKE} clean ADJ=yes

clean_b25_tgt:
	cd modules/B2.5; ${MAKE} clean TGT=yes

clean_b25_hess_tgt:
	cd modules/B2.5; ${MAKE} clean HESS_TGT=yes

clean_b25_openmp:
	cd modules/B2.5; ${MAKE} clean ${OMP_OPTB}

clean_b25_mpi:
	cd modules/B2.5; ${MAKE} clean ${MPI_OPTS}

clean_b25_openmp_mpi:
	cd modules/B2.5; ${MAKE} clean ${OMP_OPTB} ${MPI_OPTS}

clean_b25_mpi_openmp: clean_b25_openmp_mpi

clean_b25_nox:
	cd modules/B2.5; ${MAKE} clean ${OPT_NOX}

clean_b25_nox_mpi:
	cd modules/B2.5; ${MAKE} clean ${MPI_OPTS} ${OPT_NOX}

clean_b25_nox_openmp:
	cd modules/B2.5; ${MAKE} clean ${OMP_OPTB} ${OPT_NOX}

clean_b25_nox_openmp_mpi:
	cd modules/B2.5; ${MAKE} clean ${OMP_OPTB} ${MPI_OPTS} ${OPT_NOX}

clean_b25_nox_mpi_openmp: clean_b25_openmp_mpi

clean_b25_ig:
	cd modules/B2.5; ${MAKE} clean USE_IMPGYRO=-DUSE_IMPGYRO

clean_b25eirene:
	cd modules/Eirene; ${MAKEF} clean USE_B25=-DB25_EIRENE
	cd modules/B2.5;   ${MAKE} clean USE_EIRENE=-DB25_EIRENE

clean_b25eirene_mpi:
	cd modules/Eirene; ${MAKEF} clean USE_B25=-DB25_EIRENE ${MPI_OPTS}
	cd modules/B2.5;   ${MAKE} clean USE_EIRENE=-DB25_EIRENE ${MPI_OPTS}

clean_b25eirene_openmp:
	cd modules/Eirene; ${MAKEF} clean USE_B25=-DB25_EIRENE ${OMP_OPTE}
	cd modules/B2.5;   ${MAKE} clean USE_EIRENE=-DB25_EIRENE ${OMP_OPTB}

clean_b25eirene_nox_openmp:
	cd modules/Eirene; ${MAKEF} clean USE_B25=-DB25_EIRENE ${OMP_OPTE} ${OPT_NOX}
	cd modules/B2.5;   ${MAKE} clean USE_EIRENE=-DB25_EIRENE ${OMP_OPTB} ${OPT_NOX}

clean_b25eirene_openmp_mpi:
	cd modules/Eirene; ${MAKEF} clean USE_B25=-DB25_EIRENE ${OMP_OPTE} ${MPI_OPTS}
	cd modules/B2.5;   ${MAKE} clean USE_EIRENE=-DB25_EIRENE ${OMP_OPTB} ${MPI_OPTS}

clean_b25eirene_nox_openmp_mpi:
	cd modules/Eirene; ${MAKEF} clean USE_B25=-DB25_EIRENE ${OMP_OPTE} ${MPI_OPTS} ${OPT_NOX}
	cd modules/B2.5;   ${MAKE} clean USE_EIRENE=-DB25_EIRENE ${OMP_OPTB} ${MPI_OPTS} ${OPT_NOX}

clean_b25eirene_mpi_openmp: clean_b25eirene_openmp_mpi

clean_b25eirene_nox_mpi_openmp: clean_b25eirene_nox_openmp_mpi

# The coupled MPI Eirene of the *_openmp_mpi_alt targets is cleaned by clean_b25eirene_mpi
clean_b25eirene_openmp_mpi_alt:
	cd modules/B2.5;   ${MAKE} clean USE_EIRENE=-DB25_EIRENE ${OMP_OPTB} ${MPI_OPTS} ${ALT_OPTS}

clean_b25eirene_nox_openmp_mpi_alt:
	cd modules/B2.5;   ${MAKE} clean USE_EIRENE=-DB25_EIRENE ${OMP_OPTB} ${MPI_OPTS} ${ALT_OPTS} ${OPT_NOX}

clean_b25eirene_nox:
	cd modules/Eirene; ${MAKEF} clean USE_B25=-DB25_EIRENE ${OPT_NOX}
	cd modules/B2.5;   ${MAKE} clean USE_EIRENE=-DB25_EIRENE ${OPT_NOX}

clean_b25eirene_nox_mpi:
	cd modules/Eirene; ${MAKEF} clean USE_B25=-DB25_EIRENE ${MPI_OPTS} ${OPT_NOX}
	cd modules/B2.5;   ${MAKE} clean USE_EIRENE=-DB25_EIRENE ${MPI_OPTS} ${OPT_NOX}

clean_b25eirene_ig:
	cd modules/Eirene; ${MAKEF} clean USE_B25=-DB25_EIRENE   USE_IMPGYRO=-DUSE_IMPGYRO
	cd modules/B2.5;   ${MAKE} clean USE_EIRENE=-DB25_EIRENE USE_IMPGYRO=-DUSE_IMPGYRO

clean_uinp:
	cd modules/Uinp; ${MAKE} clean

clean_uinp_openmp:
	cd modules/Uinp; ${MAKE} clean ${OMP_OPTB}

clean_uinp_mpi:
	cd modules/Uinp; ${MAKE} clean ${MPI_OPTS}

clean_uinp_openmp_mpi:
	cd modules/Uinp; ${MAKE} clean ${OMP_OPTB} ${MPI_OPTS}

clean_uinp_mpi_openmp: clean_uinp_openmp_mpi

clean_triang:
	cd modules/Triang; ${MAKE} clean

clean_triang_nox:
	cd modules/Triang; ${MAKE} clean ${OPT_NOX}

clean_triang_mpi:
	cd modules/Triang; ${MAKE} clean ${MPI_OPTS}

clean_triang_nox_mpi:
	cd modules/Triang; ${MAKE} clean ${MPI_OPTS} ${OPT_NOX}

clean_amds:
	cd modules/amds; ${MAKE} clean

clean_fxdr:
	cd modules/fxdr; ${MAKE} clean

clean_sonnet-light:
	cd modules/Sonnet-light; ${MAKE} clean

ifndef SOLPS4_MISSING
clean_b2sxdr:
	cd modules/solps4-5; ${MAKE} clean
endif

clean_manual:
	cd doc/solps; ${MAKE} clean
	cd modules/Eirene; ${MAKEF} clean_manual

# help
help:
	@echo "                 solps : compile serial version (main codes)"
	@echo "             solps_mpi : compile MPI version (main codes)"
	@echo "          solps_openmp : compile OpenMP version (main codes)"
	@echo "      solps_openmp_mpi : compile OpenMP+MPI version (main codes)"
	@echo "           solps_debug : compile debug version (serial) (main codes)"
	@echo "       solps_mpi_debug : compile debug version (MPI) (main codes)"
	@echo "    solps_openmp_debug : compile debug version (OpenMP) (main codes)"
	@echo "solps_openmp_mpi_debug : compile debug version (OpenMP+MPI) (main codes)"
	@echo "                   all : compile serial version (all codes)"
	@echo "               all_mpi : compile MPI version (all codes)"
	@echo "            all_openmp : compile OpenMP version (all codes)"
	@echo "             all_debug : compile debug version (serial) (all codes)"
	@echo "         all_mpi_debug : compile debug version (MPI) (all codes)"
	@echo "      all_openmp_debug : compile debug version (OpenMP) (all codes)"
	@echo "  all_openmp_mpi_debug : compile debug version (OpenMP+MPI) (all codes)"
	@echo "                   nox : compile serial version (no X main codes)"
	@echo "               all_nox : compile serial version (all no X codes)"
	@echo "               nox_mpi : compile MPI version (no X main codes)"
	@echo "           all_nox_mpi : compile MPI version (all no X codes)"
	@echo "            nox_openmp : compile OpenMP version (no X main codes)"
	@echo "        nox_openmp_mpi : compile OpenMP+MPI version (no X main codes)"
	@echo "             nox_debug : compile debug version (serial) (no X main codes)"
	@echo "         all_nox_debug : compile debug version (serial) (all no X codes)"
	@echo "         nox_mpi_debug : compile debug version (MPI) (no X main codes)"
	@echo "      nox_openmp_debug : compile debug version (OpenMP) (no X main codes)"
	@echo "     all_nox_mpi_debug : compile debug version (MPI) (all no X codes)"
	@echo "  nox_openmp_mpi_debug : compile debug version (OpenMP+MPI) (no X main codes)"
	@echo "  solps_openmp_mpi_alt : OpenMP+MPI version, plus B2.5 on OpenMP threads coupled to Eirene"
	@echo "                         on MPI ranks, on the same CPUs (b2run -a); also all_, nox_, all_nox_"
	@echo ""
	@echo "Parallel build: invoke any of the above targets with 'make -j N <target>'"
	@echo "to share N compilation jobs across modules (recommended).  The legacy form"
	@echo "'make MAKE_OPTIONS=-jN <target>' only parallelises within each sub-make."
	@echo ""
	@echo "Prerequisite targets (run once before a parallel build to avoid redundant"
	@echo "re-generation of dependency files and object lists inside each sub-make):"
	@echo "            prereqs : local + VERSION + tags + listobj + depend (all variants)"
	@echo "      prereqs_debug : same for debug builds (all variants)"
	@echo "        prereqs_nox : same for no-X11 builds (used by CI)"
	@echo "  prereqs_nox_debug : same for no-X11 debug builds (used by CI)"

# debugging aids
echo:
	@echo SOLPS_CPP = ${SOLPS_CPP}
	@echo MAKES = ${MAKES}
	@echo MAKETAGS = ${MAKETAGS}
