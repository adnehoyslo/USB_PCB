#pragma once
#include "Link.h"
#include "Streamer.hpp"

// Tilgang til streameren fra App-koden (pushImuBatch, pushPower osv.)
Protocol::Streamer& Link_Streamer();
