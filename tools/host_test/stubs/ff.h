// Minimal FatFs-erstatning som skriver til vanlige filer, kun for vertstesting av SdLogger.
#pragma once
#include <cstdint>
#include <cstdio>
#include <sys/stat.h>
typedef unsigned UINT;
typedef enum { FR_OK = 0, FR_DISK_ERR, FR_EXIST = 8 } FRESULT;
struct FIL { FILE* f; };
#define FA_WRITE 0x02
#define FA_CREATE_NEW 0x04
extern int g_fail_write;  // settes av testen for å simulere skrivefeil
inline FRESULT f_open(FIL* fp, const char* path, uint8_t mode) {
    struct stat st;
    if ((mode & FA_CREATE_NEW) && stat(path, &st) == 0) return FR_EXIST;
    fp->f = std::fopen(path, "wb");
    return fp->f ? FR_OK : FR_DISK_ERR;
}
inline FRESULT f_write(FIL* fp, const void* d, UINT n, UINT* bw) {
    if (g_fail_write) { *bw = 0; return FR_DISK_ERR; }
    *bw = static_cast<UINT>(std::fwrite(d, 1, n, fp->f));
    return FR_OK;
}
inline FRESULT f_sync(FIL* fp) { std::fflush(fp->f); return FR_OK; }
inline FRESULT f_close(FIL* fp) { std::fclose(fp->f); return FR_OK; }
