# SOLPS-ITER examples

Some complete cases are available as starting points at the web location:
https://zenodo.org/communities/solps/ and are labelled according to their
corresponding SOLPS-ITER version.

The files contained in this directory are GIT version-controlled and thus
only small addenda to the full cases above.

The set of switches necessary to add to a `b2mn.dat` file to reproduce 5.0
behaviour are given in the `b2mn.dat.5.0` file.

The set of switches necessary to add to a `b2mn.dat` file to reproduce 4.3
behaviour are given in the `b2mn.dat.4.3` file.

The `b2mn.dat.5.2` file contains the set of switches necessary to run the
5.2 model.

The `b2mn.dat.drifts` file is a stencil containing the recommended set of
switches necessary for setting up a case with full drifts, using the 5.2
physics model.

# Fetching External Data Examples

Each `*.tar.gz.md5` file in this directory stands for one example stored in
the Zenodo record named by `EXTERNALDATA` in the `Makefile`. In `runs/examples`:

        make help                       # list the available examples
        make <example>                  # fetch, verify and unpack one example
        make                            # fetch, verify and unpack all of them

for instance:

        make tutorial-DivGeo_ITER_baseline_scenario

This downloads `<example>.tar.gz` from the Zenodo record, checks it against
the stored `<example>.tar.gz.md5` hash and unpacks it in a directory named
`<example>`. If the hashes differ, the download is deleted and nothing is
unpacked: the Zenodo record and the stored `.md5` file disagree, and one of
them must be corrected before the example can be fetched. Names without a
`.md5` file are refused. An example whose directory already exists is not
fetched again.

Other targets:

        make check                      # re-verify downloaded *.tar.gz files,
                                        # deleting any that do not match
        make clean                      # delete downloaded *.tar.gz files only
        make realclean                  # also delete the unpacked example
                                        # directories, with any runs made in them

# Preparing examples in ITER cluster to be downloaded by other users

It is recommend to use the command:

    make publish dir=<name_of_example_directory>

This will compress the directory as a `tar.gz` file and calculate its MD5 hash.

Then the file should be added to the Zenodo record, replacing its older version.
If the Zenodo record number changes, then it should be updated in the Makefile.
