#include "SD_CARD.hpp"
#include <cstdio>

extern "C" int SD_IsReady(void);  // user_diskio.c: kortet ikke opptatt med intern skriving

namespace {
constexpr size_t   WRITE_MIN = 512;      // skriv først når en hel sektor er klar (færre, jevnere skrivinger)
constexpr size_t   WRITE_MAX = 1024;
constexpr uint32_t SYNC_INTERVAL_MS = 5000;
}  // namespace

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
        // Hovedløkken skal aldri sitte fast og vente på kortet: SD-kort kan bruke 50-250 ms på interne operasjoner,
        // og da stopper både IMU-henting og USB. Vi skriver derfor bare når kortet melder seg klart, og lar køen
        // (8 kB) vokse mens det er opptatt.
        const size_t pending = s.pendingSdBytes();
        if (pending >= WRITE_MIN && SD_IsReady()) {
            const uint8_t* data = nullptr;
            size_t n = s.peekSd(data);
            if (n > WRITE_MAX) n = WRITE_MAX;
            UINT written = 0;
            if (f_write(&file_, data, static_cast<UINT>(n), &written) != FR_OK || written != n) {
                error_ = true;
                closeFile();
            } else {
                s.consumeSd(n);
            }
        }
        if (open_ && nowMs - lastSyncMs_ >= SYNC_INTERVAL_MS && SD_IsReady()) {  // tåler strømbrudd (maks ~5 s tapt)
            if (f_sync(&file_) != FR_OK) {
                error_ = true;
                closeFile();
            }
            lastSyncMs_ = nowMs;
        }
    }

    s.setStatusFlags(static_cast<uint8_t>((open_ ? 1 : 0) | (error_ ? 2 : 0)));
}
