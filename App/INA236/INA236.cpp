#pragma once
#include "main.h" // gir deg I2C_HandleTypeDef osv.

// Definerer alle registerene i INA236
enum class Registers : uint8_t {
    Configuration = 0x00,
    Shunt_Voltage = 0x01,
    Bus_Voltage = 0x02,
    Power = 0x03,
    Current = 0x04,
    Calibration = 0x05,
    Mask_Enable = 0x06,
    Alert_Limit = 0x07,
    Manufacturer_ID = 0x3E,
    Device_ID = 0x3F
}






/* 
CONFIG INA236:
- Ønsker +/- 20.48mV på begge, Config register bit 12 = 1b
- Tenker å sample på 1kHz, det betyr INA236 output registers må oppdateres hvert 1ms.
- Ønsker ingen AVG da det fort sprenger tidsbudsjett, Config register bit 11-9 = 000b, dette er default
- Config register bit 8-6 = 001b, VBUS convertion time = 204us
- Config register bit 5-3 = 001b, V SHUNT converstion time = 204us
- TOTALT 408 us converstion time som gir tid til I2C og andre ting å hente dataen.
*/

/* 
Calibration INA236:
- SHUNT_CAL = 0.00512/(Current_LSB x Rshunt)
- SHUNT_CAL = 0.00512/()
*/