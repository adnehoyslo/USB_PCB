#pragma once
// Logger som skriver de samme pakkene som sendes over USB til en fil på SD-kortet (LOGnnn.BIN).
// Slås av/på med SD-biten i strøm-kommandoen fra PC. Filene kan gjøres om til CSV med tools/decode_log.py.
#include "Streamer.hpp"
#include "ff.h"
#include <cstdint>

class SdLogger {
public:
    // Kalles hver runde i App_Loop. Åpner/lukker fil etter behov og tømmer SD-køen i Streamer.
    void poll(Protocol::Streamer& streamer, uint32_t nowMs);
    bool isOpen() const { return open_; }
    bool hasError() const { return error_; }

private:
    bool openNewFile();
    void closeFile();

    FIL file_;
    bool open_ = false;
    bool error_ = false;       // låst til SD-logging slås av igjen
    uint32_t lastSyncMs_ = 0;
};
