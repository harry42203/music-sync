/*
 * musicsync-ipodpatcher: adds or removes the RockWheel bootloader on an iPod
 * Video, with ipodpatcher's own code, on the disk passed as descriptor 3.
 *
 *   musicsync-ipodpatcher --fd N info                 what the firmware partition holds, as JSON
 *   musicsync-ipodpatcher --fd N add-bootloader FILE  FILE is a .ipod bootloader (bootloader-ipodvideo.ipod)
 *   musicsync-ipodpatcher --fd N delete-bootloader
 *
 * N is the open disk's file descriptor, inherited from the parent.
 *
 * Exit codes: 0 done; 1 the helper itself failed (usage, memory); 2 the
 * disk isn't an iPod this can change (unreadable, Mac-formatted, a model
 * ipodpatcher doesn't know, no bootloader to remove), nothing written;
 * 3 the change failed (a read-only descriptor, a wrong or damaged file, a
 * write error). ipodpatcher's own messages go to standard error.
 *
 * Copyright (C) 2026 Ballycon
 *
 * This program is free software; you can redistribute it and/or
 * modify it under the terms of the GNU General Public License
 * as published by the Free Software Foundation; either version 2
 * of the License, or (at your option) any later version.
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "ipodio.h"
#include "ipodpatcher.h"

enum { DONE = 0, FAILED = 1, NOT_THIS = 2, WRITE_FAILED = 3 };

/* ipodio-fd.c's descriptor */
extern int ipodio_fd;

static void json_text(const char* key, const char* value, int last)
{
    if (value == NULL) {
        printf("\"%s\": null%s", key, last ? "" : ", ");
    } else {
        /* (ipodpatcher's names have no quotes or backslashes) */
        printf("\"%s\": \"%s\"%s", key, value, last ? "" : ", ");
    }
}

static void print_info(struct ipod_t* ipod, int known)
{
    struct ipod_directory_t* first = &ipod->ipod_directory[0];
    struct ipod_directory_t* osos = &ipod->ipod_directory[ipod->ososimage];
    int has = known ? ipod_has_bootloader(ipod) : first->entryOffset != 0;

    printf("{");
    printf("\"sector_size\": %d, ", ipod->sector_size);
    printf("\"macpod\": %s, ", ipod->macpod ? "true" : "false");
    printf("\"model\": %d, ", known ? ipod->modelnum : 0);
    json_text("modelstr", known ? ipod->modelstr : NULL, 0);
    json_text("target", known ? ipod->targetname : NULL, 0);
    printf("\"ramsize\": %d, ", ipod->ramsize);
    printf("\"osos_version\": %u, ", (unsigned)osos->vers);
    printf("\"nimages\": %d, ", ipod->nimages);
    printf("\"osos_index\": %d, ", ipod->ososimage);
    printf("\"fw_start\": %lld, ", (long long)ipod->start);
    printf("\"fw_size\": %lld, ", (long long)ipod->pinfo[0].size * ipod->sector_size);
    printf("\"has_bootloader\": %s, ", has ? "true" : "false");
    /* the bootloader's bytes: after Apple's firmware in the first image */
    printf("\"boot_offset\": %lld, ",
           has ? (long long)(ipod->fwoffset + first->devOffset + first->entryOffset) : 0LL);
    printf("\"boot_len\": %lld", has ? (long long)first->len - first->entryOffset : 0LL);
    printf("}\n");
}

int main(int argc, char** argv)
{
    struct ipod_t ipod;
    int known;
    char* end = NULL;
    const char* action;

    if (argc > 2 && strcmp(argv[1], "--fd") == 0) {
        ipodio_fd = (int)strtol(argv[2], &end, 10);
    }
    if (end == NULL || *end != 0 || end == argv[2] || ipodio_fd < 0) {
        argc = 0;   /* the usage below */
    } else {
        argc -= 2;
        argv += 2;
    }
    action = argc > 1 ? argv[1] : "";

    if (!(strcmp(action, "info") == 0 && argc == 2)
        && !(strcmp(action, "add-bootloader") == 0 && argc == 3)
        && !(strcmp(action, "delete-bootloader") == 0 && argc == 2)) {
        fprintf(stderr, "Usage: musicsync-ipodpatcher --fd N info | add-bootloader FILE | delete-bootloader\n"
                        "(N: the open disk's file descriptor)\n");
        return FAILED;
    }

    memset(&ipod, 0, sizeof(ipod));
    if (ipod_alloc_buffer(&ipod, BUFFER_SIZE) < 0) {
        fprintf(stderr, "[ERR]  Failed to allocate memory buffer\n");
        return FAILED;
    }
    if (ipod_open(&ipod, 0) < 0) {
        return NOT_THIS;
    }
    if (read_partinfo(&ipod, 0) < 0 || ipod.pinfo[0].start == 0) {
        fprintf(stderr, "[ERR]  The disk's partitions aren't an iPod's\n");
        return NOT_THIS;
    }
    if (read_directory(&ipod) < 0 || ipod.nimages <= 0) {
        fprintf(stderr, "[ERR]  Couldn't read the firmware partition's directory\n");
        return NOT_THIS;
    }
    known = getmodel(&ipod, ipod.ipod_directory[ipod.ososimage].vers >> 8) == 0;
    if (ipod_get_xmlinfo(&ipod) == 0) {
        ipod_get_ramsize(&ipod);
    }

    if (strcmp(action, "info") == 0) {
        print_info(&ipod, known);
        return DONE;
    }

    /* as ipodpatcher's main(): no bootloader on a Mac-formatted iPod */
    if (ipod.macpod) {
        fprintf(stderr, "[ERR]  The iPod is Mac-formatted\n");
        return NOT_THIS;
    }
    if (!known) {
        fprintf(stderr, "[ERR]  Unknown version number in firmware (%08x)\n",
                ipod.ipod_directory[ipod.ososimage].vers);
        return NOT_THIS;
    }
    if (ipod_reopen_rw(&ipod) < 0) {
        return WRITE_FAILED;
    }

    if (strcmp(action, "add-bootloader") == 0) {
        if (add_bootloader(&ipod, argv[2], FILETYPE_DOT_IPOD) < 0) {
            fprintf(stderr, "[ERR]  --add-bootloader failed.\n");
            return WRITE_FAILED;
        }
        fprintf(stderr, "[INFO] Bootloader %s written to device.\n", argv[2]);
    } else {
        if (!ipod_has_bootloader(&ipod)) {
            fprintf(stderr, "[ERR]  No bootloader detected.\n");
            return NOT_THIS;
        }
        if (delete_bootloader(&ipod) < 0) {
            fprintf(stderr, "[ERR]  --delete-bootloader failed.\n");
            return WRITE_FAILED;
        }
        fprintf(stderr, "[INFO] Bootloader removed.\n");
    }
    if (fsync(ipod.dh) < 0) {
        perror("[ERR]  Flushing the disk failed");
        return WRITE_FAILED;
    }
    return DONE;
}
