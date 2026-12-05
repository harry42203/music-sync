/*
 * ipodpatcher's disk I/O (ipodio.h) on a disk that is already open: a file
 * descriptor Music Sync gets from UDisks (Block.OpenDevice) after the
 * system has asked for a password, and passes on to this helper (--fd N).
 *
 * It is ipodio-posix.c's Linux code with the opening taken out: the helper
 * never opens a device by name, so it needs no rights of its own. The
 * rest (the sector size, the geometry, the SCSI inquiry, reads and writes)
 * is ipodio-posix.c's, unchanged.
 *
 * Copyright (C) 2006-2007 Dave Chapman (ipodio-posix.c)
 * Copyright (C) 2026 Ballycon (the changes for an inherited descriptor)
 *
 * This program is free software; you can redistribute it and/or
 * modify it under the terms of the GNU General Public License
 * as published by the Free Software Foundation; either version 2
 * of the License, or (at your option) any later version.
 */

#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/types.h>
#include <unistd.h>

#include <linux/fs.h>
#include <linux/hdreg.h>
#include <scsi/scsi_ioctl.h>
#include <scsi/sg.h>

#include "ipodio.h"

/* The disk, as the parent process passed it on (set by the helper's main) */
int ipodio_fd = -1;

static void get_geometry(struct ipod_t* ipod)
{
    struct hd_geometry geometry;

    if (!ioctl(ipod->dh, HDIO_GETGEO, &geometry)) {
        /* never use geometry.cylinders - it is truncated */
        ipod->num_heads = geometry.heads;
        ipod->sectors_per_track = geometry.sectors;
    } else {
        ipod->num_heads = 0;
        ipod->sectors_per_track = 0;
    }
}

int ipod_scsi_inquiry(struct ipod_t* ipod, int page_code,
                      unsigned char* buf, int bufsize)
{
    unsigned char cdb[6];
    struct sg_io_hdr hdr;
    unsigned char sense_buffer[255];

    memset(&hdr, 0, sizeof(hdr));

    hdr.interface_id = 'S'; /* this is the only choice we have! */
    hdr.flags = SG_FLAG_LUN_INHIBIT; /* this would put the LUN to 2nd byte of cdb*/

    /* Set xfer data */
    hdr.dxferp = buf;
    hdr.dxfer_len = bufsize;

    /* Set sense data */
    hdr.sbp = sense_buffer;
    hdr.mx_sb_len = sizeof(sense_buffer);

    /* Set the cdb format */
    cdb[0] = 0x12;
    cdb[1] = 1;   /* Enable Vital Product Data (EVPD) */
    cdb[2] = page_code & 0xff;
    cdb[3] = 0;
    cdb[4] = 0xff;
    cdb[5] = 0; /* For control filed, just use 0 */

    hdr.dxfer_direction = SG_DXFER_FROM_DEV;
    hdr.cmdp = cdb;
    hdr.cmd_len = 6;

    int ret = ioctl(ipod->dh, SG_IO, &hdr);

    if (ret < 0) {
        return -1;
    } else {
        return 0;
    }
}

void ipod_print_error(char* msg)
{
    perror(msg);
}

/* The descriptor is already open: check it is, and read the disk's details */
int ipod_open(struct ipod_t* ipod, int silent)
{
    if (fcntl(ipodio_fd, F_GETFL) < 0) {
        if (!silent) fprintf(stderr, "[ERR]  No disk on file descriptor %d\n", ipodio_fd);
        return -1;
    }
    ipod->dh = ipodio_fd;
    /* ipodpatcher reads the partition table without seeking, as from a
       fresh open; the descriptor is shared with the app, so start there */
    if (lseek(ipod->dh, 0, SEEK_SET) < 0) {
        if (!silent) perror("[ERR]  Seeking to the start of the disk failed");
        return -1;
    }
    snprintf(ipod->diskname, sizeof(ipod->diskname), "(descriptor %d)", ipodio_fd);

    if (ioctl(ipod->dh, BLKSSZGET, &ipod->sector_size) < 0) {
        /* an image file in the tests */
        ipod->sector_size = 512;
    }

    get_geometry(ipod);

    return 0;
}

/* Nothing to reopen: the descriptor has to have been opened for writing */
int ipod_reopen_rw(struct ipod_t* ipod)
{
    int flags = fcntl(ipod->dh, F_GETFL);

    if (flags < 0 || (flags & O_ACCMODE) != O_RDWR) {
        fprintf(stderr, "[ERR]  The disk was opened for reading only\n");
        return -1;
    }
    return 0;
}

int ipod_close(struct ipod_t* ipod)
{
    close(ipod->dh);
    ipod->dh = -1;
    return 0;
}

int ipod_alloc_buffer(struct ipod_t* ipod, int bufsize)
{
    ipod->sectorbuf = malloc(bufsize);
    if (ipod->sectorbuf== NULL) {
        return -1;
    }
    return 0;
}

int ipod_dealloc_buffer(struct ipod_t* ipod)
{
    if (ipod->sectorbuf == NULL) {
        return -1;
    }
    free(ipod->sectorbuf);
    ipod->sectorbuf = NULL;
    return 0;
}

int ipod_seek(struct ipod_t* ipod, unsigned long pos)
{
    off_t res;

    res = lseek(ipod->dh, pos, SEEK_SET);

    if (res == -1) {
       return -1;
    }
    return 0;
}

ssize_t ipod_read(struct ipod_t* ipod, int nbytes)
{
    if(ipod->sectorbuf == NULL) {
        return -1;
    }
    return read(ipod->dh, ipod->sectorbuf, nbytes);
}

ssize_t ipod_write(struct ipod_t* ipod, int nbytes)
{
    if(ipod->sectorbuf == NULL) {
        return -1;
    }
    return write(ipod->dh, ipod->sectorbuf, nbytes);
}
