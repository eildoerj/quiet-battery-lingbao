/* Minimal rc.exe stand-in for a MinGW-only build: forwards the MSVC rc.exe
 * arguments that build.rs uses (/nologo /fo <out> <in>) to windres.
 * Uses _spawnl instead of system() so quoted paths are not mangled by cmd. */
#include <process.h>
#include <stdio.h>
#include <string.h>

#ifndef WINDRES
#define WINDRES "windres.exe"
#endif

int main(int argc, char **argv) {
    const char *out = NULL, *in = NULL;
    for (int i = 1; i < argc; i++) {
        if (!_stricmp(argv[i], "/nologo")) continue;
        if (!_stricmp(argv[i], "/fo") && i + 1 < argc) { out = argv[++i]; continue; }
        in = argv[i];
    }
    if (!out || !in) {
        fprintf(stderr, "rcshim: expected /fo <out> <in>\n");
        return 2;
    }
    intptr_t rc = _spawnlp(_P_WAIT, WINDRES, WINDRES, "-O", "coff", "-o", out, in, (char *)NULL);
    if (rc < 0) {
        perror("rcshim: windres");
        return 3;
    }
    return (int)rc;
}

