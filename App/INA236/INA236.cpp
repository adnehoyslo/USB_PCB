#include "INA236.hpp"
#include "i2c.h"
#include "stm32g4xx_hal_i2c.h"
#include <cstdint>



HAL_StatusTypeDef INA236::CONFIG(ADCRange ADCRANGE, AVG Averaging, ConversionTime VBUSCT, ConversionTime VSHCT) {
    uint16_t MemAddress = static_cast<uint16_t>(INA236_Registers::Configuration);
    
    // Henter ut tallverdier og flytter bitsene til riktig plass ved bitvis shift (<<)
    uint16_t ADCRANGE_RAW = static_cast<uint16_t> (ADCRANGE) << 12; // bit 12
    uint16_t AVG_RAW = static_cast<uint16_t> (Averaging) << 9; // bit 11-9
    uint16_t VBUSCT_RAW = static_cast<uint16_t> (VBUSCT) << 6; // bit 8-6
    uint16_t VSHCT_RAW = static_cast<uint16_t> (VSHCT) << 3; // bit 5-3

    // Default verdier som jeg ikke skal endre, flyttes også til riktig plass
    uint16_t RST = 0b0 << 15; //bit 15
    uint16_t RESERVED = 0b0 << 13; // bit 14-13
    uint16_t MODE = 0b111; // bit 2-0

    //Setter sammen alt til en 16bit verdi som skal skrives i registeret
    uint16_t ConfigValue = ADCRANGE_RAW | AVG_RAW | VBUSCT_RAW | VSHCT_RAW | RST | RESERVED | MODE;
    
    // Deler til 2 bytes og samler de i en array
    uint8_t high_byte = (ConfigValue >> 8) & 0xFF;
    uint8_t low_byte = ConfigValue & 0xFF;
    uint8_t bytesToSend[2] = {high_byte, low_byte};

    return HAL_I2C_Mem_Write(&hi2c1, Device_Address_raw, MemAddress, I2C_MEMADD_SIZE_8BIT, bytesToSend, 2, 10);
};

HAL_StatusTypeDef INA236::SHUNT_CAL(uint16_t SHUNT_CAL) {
    uint16_t MemAddress = static_cast<uint16_t> (INA236_Registers::Calibration);

    // Deler til 2 bytes og samler de i en array
    uint8_t high_byte = (SHUNT_CAL >> 8) & 0xFF;
    uint8_t low_byte = SHUNT_CAL & 0xFF;
    uint8_t bytesToSend[2] = {high_byte, low_byte};

    return HAL_I2C_Mem_Write(&hi2c1, Device_Address_raw, MemAddress, I2C_MEMADD_SIZE_8BIT, bytesToSend, 2, 10);
};

std::array<uint16_t, 3> INA236::GET_RAW_DATA(){
    std::array<uint16_t, 3> RAW_DATA;

    uint16_t Voltage_Address = static_cast<uint16_t> (INA236_Registers::Bus_Voltage);
    uint16_t Current_Address = static_cast<uint16_t> (INA236_Registers::Current);
    uint16_t Power_Address = static_cast<uint16_t> (INA236_Registers::Power);

    uint8_t Voltage_array[2];
    uint8_t Current_array[2];
    uint8_t Power_array[2];

    HAL_I2C_Mem_Read(&hi2c1, Device_Address_raw, Voltage_Address,I2C_MEMADD_SIZE_8BIT, Voltage_array, 2, 10);
    HAL_I2C_Mem_Read(&hi2c1, Device_Address_raw, Current_Address,I2C_MEMADD_SIZE_8BIT, Current_array, 2, 10);
    HAL_I2C_Mem_Read(&hi2c1, Device_Address_raw, Power_Address,I2C_MEMADD_SIZE_8BIT, Power_array, 2, 10);

    RAW_DATA[static_cast<uint8_t>(DataIndex::Voltage)] = static_cast<uint16_t> (Voltage_array[0]) << 8 | Voltage_array[1];
    RAW_DATA[static_cast<uint8_t>(DataIndex::Current)] = static_cast<uint16_t> (Current_array[0]) << 8 | Current_array[1];
    RAW_DATA[static_cast<uint8_t>(DataIndex::Power)] = static_cast<uint16_t> (Power_array[0]) << 8 | Power_array[1];
    return RAW_DATA;
};



