# The helper Music Sync uses to add and remove the RockWheel bootloader:
# ipodpatcher's own code (ipodpatcher/, unchanged from RockWheel 2.2.1) on a
# disk the app opened through UDisks and passed on as file descriptor 3.
#
#   make                  the helper
#   make ipodpatcher-ref  ipodpatcher's own tool from the same sources (for the tests)
#   make install DESTDIR=… PREFIX=/usr

CC ?= cc
CFLAGS ?= -O2
CFLAGS += -Wall -W -std=gnu99 -Iipodpatcher
PREFIX ?= /usr/local

LIB = ipodpatcher/ipodpatcher.c ipodpatcher/fat32format.c ipodpatcher/arc4.c ipodpatcher/ipodpatcher_aupd.c
HEADERS = ipodpatcher/ipodpatcher.h ipodpatcher/ipodio.h ipodpatcher/parttypes.h ipodpatcher/arc4.h

all: musicsync-ipodpatcher

musicsync-ipodpatcher: musicsync-ipodpatcher.c ipodio-fd.c $(LIB) $(HEADERS)
	$(CC) $(CFLAGS) -o $@ musicsync-ipodpatcher.c ipodio-fd.c $(LIB) $(LDFLAGS)

ipodpatcher-ref: ipodpatcher/main.c ipodpatcher/ipodio-posix.c $(LIB) $(HEADERS)
	$(CC) $(CFLAGS) -DVERSION='"(reference build)"' -o $@ ipodpatcher/main.c ipodpatcher/ipodio-posix.c $(LIB) $(LDFLAGS)

install: musicsync-ipodpatcher
	install -Dm755 musicsync-ipodpatcher $(DESTDIR)$(PREFIX)/bin/musicsync-ipodpatcher

clean:
	rm -f musicsync-ipodpatcher ipodpatcher-ref

.PHONY: all install clean
