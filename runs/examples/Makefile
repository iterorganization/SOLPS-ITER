# Makefile for fetching large external data

# Shared asset directory is possible on ITER cluster
EXTERNALDATA ?= https://zenodo.org/records/25416265

HASHES := $(wildcard *.md5)
ASSETS = $(HASHES:%.tar.gz.md5=%)

# The shell in which to execute make rules.
SHELL = /bin/sh

all : $(ASSETS)

% :
	@echo $*
	@test -f $*.tar.gz.md5 || { echo "No checksum file $*.tar.gz.md5: unknown example '$*'"; exit 1; }
	@rm -f $*.tar.gz
	wget ${EXTERNALDATA}/files/$*.tar.gz
	@echo "$$(cat $*.tar.gz.md5)  $*.tar.gz" | md5sum --check - \
	  || { echo "Checksum mismatch for $*.tar.gz (Zenodo record vs. stored .md5): download removed"; \
	       rm -f $*.tar.gz; exit 1; }
	mkdir $*.tmp ; tar -xhmzf $*.tar.gz -C $*.tmp
	[ `echo $*.tmp/* | wc -w` -eq 1 ] && (mv $*.tmp/$* . ; rm -Rf $*.tmp) || (mv $*.tmp $*)

# Remove the downloaded archives, keeping the unpacked examples
clean:
	rm -f $(ASSETS:%=%.tar.gz)

# Do not use unless really necessary: also removes the unpacked example
# directories, including any runs made inside them
realclean: clean
	rm -rf $(ASSETS) $(ASSETS:%=%.tmp)

publish:
	if test -d "$(dir)"; then \
		echo Preparing $(dir) for publication; \
		rm -f $(dir).tar.gz ; \
		tar czf $(dir).tar.gz $(dir) ; \
		md5=$$(md5sum $(dir).tar.gz | cut -c 1-32) ;\
		echo $${md5} > $(dir).tar.gz.md5 ;\
		git add $(dir).tar.gz.md5 ;\
		echo "Do not forget to publish $(dir).tar.gz on Zenodo and update the record from $(EXTERNALDATA)" ;\
		echo "and to commit the new MD5 hash $(dir).tar.gz.md5" ;\
	else \
		echo "Missing argument dir=yourdir" ;\
	fi

# Verify the downloaded archives still present; remove any that do not match
check :
	@status=0; \
	for asset in $(ASSETS) ; \
	do test -f $${asset}.tar.gz || continue; \
	   echo "$$(cat $${asset}.tar.gz.md5)  $${asset}.tar.gz" | md5sum --check - \
	   || { echo "Removing $${asset}.tar.gz"; rm -f $${asset}.tar.gz; status=1; }; \
	done; \
	exit $${status}

# The following target is for Makefile debugging
# Example: make query-ASSETS
query-%:
	@echo $($(*))

help :
	@echo
	@echo "The following tutorials are available:"
	@echo
	@for f in $(ASSETS) ; do \
		echo "    make $${f}"; \
	done
	@echo
	@echo "You can also: "
	@echo
	@echo "    make clean     # remove downloaded archives"
	@echo "    make publish dir=yourdir # on ITER cluster"
	@echo "    make check     # re-verify downloaded archives"
	@echo
	@echo "or simply"
	@echo
	@echo "    make"
	@echo
	@echo "that will fetch, verify and unpack all tutorials."

