#pragma once
#include "INA236.hpp"
#include "main.h" // gir I2C_HandleTypeDef osv.
#include "stm32g4xx_hal_def.h"
#include "stm32g4xx_hal_i2c.h"
#include "stm32g431xx.h"
#include "i2c.h"
#include <array>
#include <cstdint>

enum class BMI270_DevAddress : uint8_t {
    BMI270 = 0x68
};

enum class BMI270_Registers : uint8_t {
    //Start register addresser for data
    GYRO_DATA_START = 0x12,
    ACC_DATA_START = 0x0C,
    TEMP_DATA_START = 0x22,
    //Andre register addresser
    CHIP_ID = 0x00,
    INTERNAL_STATUS = 0x21,
    ACC_CONF = 0x40,
    GYR_CONF = 0x42,
    INIT_CTRL = 0x59,
    PWR_CONF = 0x7C,
    PWR_CTRL = 0x7D,
    CMD = 0x7E
};

enum class BMI270_DataIndex : uint8_t {
    // IMU
    Accel_x = 0, 
    Accel_y = 1,
    Accel_z = 2,
    Gyro_x = 3,
    Gyro_y = 4,
    Gyro_z = 5
};

extern const uint8_t bmi270_config_file[];

class BMI270 {
    private: 
    BMI270_DevAddress Device_Address;
    uint8_t Device_Address_Raw;
    void loadConfigFile();

    std::array<uint8_t, 600> BufferA;
    std::array<uint8_t, 600> BufferB;
    volatile uint8_t activeBufferIndex = 0;  // 0 = A er aktiv, 1 = B er aktiv
    volatile uint16_t sampleCount = 0;       // hvor mange samples i aktiv buffer nå
    volatile bool bufferReadyToSend = false; // signaliserer til hovedløkken
    volatile uint8_t bufferIndexToSend = 0;  // hvilken (0 eller 1) som venter på sending
    volatile uint32_t bufferReadyTickMs = 0; // HAL_GetTick() da siste sample i bufferen var ferdig

    public:
    BMI270(BMI270_DevAddress Addr) : Device_Address(Addr) {
        Device_Address_Raw = static_cast<uint8_t> (Device_Address) << 1;
    }
    
    uint8_t readRegister(BMI270_Registers regAddress);
    HAL_StatusTypeDef writeRegister(BMI270_Registers regAddress, uint8_t value);

    void INIT();
    void StartDataNormal();
    void StartDataPerformance();

    HAL_StatusTypeDef StartIMUReadDMA();
    void OnSampleComplete();
    bool IsBufferReady();
    std::array<uint8_t, 600>& GetReadyBuffer();
    // Blokkerende lesing av temperatur. Må ikke kalles mens DMA-lesing pågår (se App.cpp).
    bool ReadTemperatureRaw(int16_t& raw);
    uint32_t GetReadyTickMs() const { return bufferReadyTickMs; }
    uint8_t dmaErrorCount = 0;
};

