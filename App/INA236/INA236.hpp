#pragma once
#include "main.h" // gir I2C_HandleTypeDef osv.
#include "stm32g4xx_hal_def.h"
#include "stm32g4xx_hal_i2c.h"
#include "stm32g431xx.h"
#include "i2c.h"
#include <array>

// Device Addresses 
enum class DevAddress : const uint8_t {
    INA236_VBUS = 0x49,
    INA236_TRIMMER = 0x48,
};

// Definerer alle register i INA236
enum class INA236_Registers : const uint8_t {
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
};

enum class ADCRange : const uint8_t {
    mv81_92 = 0,
    mv20_48 = 1
};

enum class AVG : const uint8_t {
    x1 = 0b000,
    x4 = 0b001,
    x16 = 0b010,
    x64 = 0b011,
    x128 = 0b100,
    x256 = 0b101,
    x512 = 0b110,
    x1024 = 0b111
};

enum class ConversionTime : const uint8_t {
    us140 = 0b000,
    us204 = 0b001,
    us332 = 0b010,
    us588 = 0b011,
    us1100 = 0b100,
    us2116 = 0b101,
    us4156 = 0b110,
    us8244 = 0b111
};

enum class DataIndex : const uint8_t { Voltage = 0, Current = 1, Power = 2};

/**
    *   @brief INA236 sensor
    *   @param Addr INA236 device adress
    *   @retval Kult
    */
class INA236 {
    private:
    DevAddress Device_Address;
    uint16_t Device_Address_raw;
    
    public:
    INA236(DevAddress Addr) : Device_Address(Addr) {
        Device_Address_raw = static_cast<uint8_t> (Device_Address) << 1; // Skifter en til venstre siden bit 0 er reservert til R/W
    };  //konstruktør

    //CONFIG og CALIB
    HAL_StatusTypeDef CONFIG(ADCRange ADCRANGE, AVG Averaging, ConversionTime VBUSCT, ConversionTime VSHCT);
    HAL_StatusTypeDef SHUNT_CAL(uint16_t SHUNT_CAL);

    //Hente DATA
    std::array<uint16_t, 3> GET_RAW_DATA();
};




