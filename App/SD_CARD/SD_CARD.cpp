#include "SD_CARD.hpp"
#include <cstdio>

bool SdLogger::openNewFile() {
    char name[16];
    for (unsigned n = 1; n < 1000; ++n) {
        std::snprintf(name, sizeof name, "LOG%03u.BIN", n);
        FRESULT r = f_open(&file_, name, FA_CREATE_NEW | FA_WRITE);
        if (r == FR_OK) return true;
        if (r != FR_EXIST) return false;  // annen feil (ikke montert, kort fullt osv.)
    }
    return false;
}

void SdLogger::closeFile() {
    if (open_) {
        f_close(&file_);
        open_ = false;
    }
}

void SdLogger::poll(Protocol::Streamer& s, uint32_t nowMs) {
    const bool want = s.isActive(Protocol::STREAM_SD_LOG);

    if (!want) {
        if (open_) {  // tøm resten av køen før vi lukker
            const uint8_t* data = nullptr;
            size_t n;
            while ((n = s.peekSd(data)) > 0) {
                UINT written = 0;
                if (f_write(&file_, data, static_cast<UINT>(n), &written) != FR_OK || written != n) break;
                s.consumeSd(n);
            }
            closeFile();
        }
        s.clearSd();
        error_ = false;
    } else if (!open_ && !error_) {
        s.clearSd();
        if (openNewFile()) {
            open_ = true;
            lastSyncMs_ = nowMs;
        } else {
            error_ = true;
        }
    }

    if (open_) {
        // Maks to biter per runde, slik at USB og kommandoer ikke sulter mens SD-kortet er tregt
        for (int i = 0; i < 2; ++i) {
            const uint8_t* data = nullptr;
            size_t n = s.peekSd(data);
            if (n == 0) break;
            if (n > 1024) n = 1024;
            UINT written = 0;
            if (f_write(&file_, data, static_cast<UINT>(n), &written) != FR_OK || written != n) {
                error_ = true;
                closeFile();
                break;
            }
            s.consumeSd(n);
        }
        if (open_ && nowMs - lastSyncMs_ >= 1000) {  // minst hvert sekund: tåler strømbrudd bedre
            if (f_sync(&file_) != FR_OK) {
                error_ = true;
                closeFile();
            }
            lastSyncMs_ = nowMs;
        }
    }

    s.setStatusFlags(static_cast<uint8_t>((open_ ? 1 : 0) | (error_ ? 2 : 0)));
}
