#include "app.hpp"
#include "main.h"
#include "stm32g4xx_hal.h"  // HAL_GetTick, HAL_Delay
#include "stm32g4xx_hal_gpio.h"
#include "usbd_cdc_if.h"    // CDC_Transmit_FS, USBD_BUSY
#include <cstdint>
#include <cstring>          // strlen
#include <cstdio>           // sprintf
#include "BMI270.hpp"

extern USBD_HandleTypeDef hUsbDeviceFS;

const uint16_t INA236_TRIMMER_CAL = 32767;
const uint16_t INA236_VBUS_CAL = 8389;

INA236 INA236_VBUS(DevAddress::INA236_VBUS);
INA236 INA236_TRIMMER(DevAddress::INA236_TRIMMER);
BMI270 IMU(BMI270_DevAddress::BMI270);


void debug_print(const char *msg)
{
    uint32_t len = strlen(msg);
    uint32_t timeout = HAL_GetTick() + 100;

    USBD_CDC_HandleTypeDef *hcdc = (USBD_CDC_HandleTypeDef*)hUsbDeviceFS.pClassData;

    // Vent til forrige sending er helt ferdig før vi starter en ny
    while (hcdc->TxState != 0 && HAL_GetTick() < timeout) {
        HAL_Delay(1);
    }

    CDC_Transmit_FS((uint8_t*)msg, len);

    // NØKKELEN: vent til DENNE sendingen faktisk er ferdig, før funksjonen returnerer
    // — ellers kan buf (kallerens stack-minne) bli gjenbrukt mens USB fortsatt sender fra den
    timeout = HAL_GetTick() + 100;
    while (hcdc->TxState != 0 && HAL_GetTick() < timeout) {
        HAL_Delay(1);
    }
}

void ProcessAndPrintIMUData(void){   

    GPIO_PinState SW21_state = HAL_GPIO_ReadPin(SW21_GPIO_Port, SW21_Pin);
    GPIO_PinState SW22_state = HAL_GPIO_ReadPin(SW22_GPIO_Port, SW22_Pin);

    if (SW21_state == GPIO_PIN_RESET && SW22_state == GPIO_PIN_RESET) {
        return;
    }
    std::array<int16_t, 6> imuData = IMU.IMU_DATA();
    uint8_t rawTemp[2];
    HAL_I2C_Mem_Read(&hi2c2, static_cast<uint8_t>(BMI270_DevAddress::BMI270) << 1,
                      static_cast<uint8_t>(BMI270_Registers::TEMP_DATA_START),
                      I2C_MEMADD_SIZE_8BIT, rawTemp, 2, 10);
    int16_t rawTempValue = static_cast<int16_t>(static_cast<uint16_t>(rawTemp[1]) << 8 | rawTemp[0]);

    // Skaleringsfaktorer - ANTAR ±8g og ±2000dps (fabrikk-default) - VERIFISER I DATABLADET SENERE
    constexpr float ACC_SENSITIVITY = 4096.0f;  // LSB/g ved ±8g
    constexpr float GYR_SENSITIVITY = 16.4f;    // LSB/(°/s) ved ±2000dps

    float accelX = imuData[0] / ACC_SENSITIVITY;
    float accelY = imuData[1] / ACC_SENSITIVITY;
    float accelZ = imuData[2] / ACC_SENSITIVITY;
    float gyroX  = imuData[3] / GYR_SENSITIVITY;
    float gyroY  = imuData[4] / GYR_SENSITIVITY;
    float gyroZ  = imuData[5] / GYR_SENSITIVITY;

    // Temperaturformel fra databladet: (raw / 512) + 23
    float tempC = (rawTempValue == -32768) ? -999.0f : (static_cast<float>(rawTempValue) / 512.0f) + 23.0f;

    char buf[160];
    if (SW21_state == GPIO_PIN_SET && SW22_state == GPIO_PIN_SET) {
        sprintf(buf, "aX:%.2f,aY:%.2f,aZ:%.2f,gX:%.2f,gY:%.2f,gZ:%.2f,t:%.2f\r\n",
            accelX, accelY, accelZ, gyroX, gyroY, gyroZ, tempC);
    } 
    
    else if (SW21_state == GPIO_PIN_SET && SW22_state == GPIO_PIN_RESET) {
        sprintf(buf, "aX:%.2f,aY:%.2f,aZ:%.2f\r\n",
            accelX, accelY, accelZ);
    }
    else if (SW21_state == GPIO_PIN_RESET && SW22_state == GPIO_PIN_SET) {
        sprintf(buf, "gX:%.2f,gY:%.2f,gZ:%.2f\r\n",
            gyroX, gyroY, gyroZ);
    }
    
    debug_print(buf);
}

void ProcessAndPrintINA236Data(void){
    std::array<uint16_t, 3> VBUS_DATA = INA236_VBUS.GET_RAW_DATA();
    std::array<uint16_t, 3> TRIMMER_DATA = INA236_TRIMMER.GET_RAW_DATA();

    uint16_t raw_vbus_voltage = VBUS_DATA[static_cast<uint8_t>(DataIndex::Voltage)];
    uint16_t raw_vbus_current = VBUS_DATA[static_cast<uint8_t>(DataIndex::Current)];
    uint16_t raw_vbus_power = VBUS_DATA[static_cast<uint8_t>(DataIndex::Power)];

    uint16_t raw_trimmer_voltage = TRIMMER_DATA[static_cast<uint8_t>(DataIndex::Voltage)];
    uint16_t raw_trimmer_current = TRIMMER_DATA[static_cast<uint8_t>(DataIndex::Current)];
    uint16_t raw_trimmer_power = TRIMMER_DATA[static_cast<uint8_t>(DataIndex::Power)];


    // Bus voltage LSB er fast 1.6mV/bit (uavhengig av ADCRANGE)
    double VBUS_VOLTAGE_mV = static_cast<double>(raw_vbus_voltage) * 1.6f;
    double TRIMMER_VOLTAGE_mV = static_cast<double>(raw_trimmer_voltage) * 1.6f;

    // Current LSB = design-maks-strøm / 32768 (regnet ut tidligere: 0.5A / 32768)
    double VBUS_CURRENT_mA = static_cast<double>(raw_vbus_current) * 0.015259f * 50;
    double TRIMMER_CURRENT_mA = static_cast<double>(raw_trimmer_current) * 0.00390625f * 50;

    float VBUS_Power_mW = static_cast<float>(raw_vbus_power) * 0.48828f *10;
    float TRIMMER_Power_mW = static_cast<float>(raw_trimmer_power) * 0.125f *10;

    char buf[160];
    sprintf(buf, "VBUS_V:%.2f,VBUS_I:%.2f,VBUS_P:%.2f,TRIMMER_V:%.2f,TRIMMER_I:%.2f,TRIMMER_P:%.2f\r\n",
        VBUS_VOLTAGE_mV, VBUS_CURRENT_mA, VBUS_Power_mW,
        TRIMMER_VOLTAGE_mV, TRIMMER_CURRENT_mA, TRIMMER_Power_mW);
    debug_print(buf);
}

extern "C" void App_Init(void)
{
    INA236_VBUS.CONFIG(ADCRange::mv20_48, AVG::x1, ConversionTime::us204, ConversionTime::us204);
    INA236_VBUS.SHUNT_CAL(INA236_VBUS_CAL);

    INA236_TRIMMER.CONFIG(ADCRange::mv20_48, AVG::x64, ConversionTime::us140, ConversionTime::us140);
    INA236_TRIMMER.SHUNT_CAL(INA236_TRIMMER_CAL);

    IMU.INIT();
    HAL_Delay(500);
    IMU.StartDataPerformance();
    HAL_Delay(500);
}

extern "C" void App_Loop(void)
{   
    GPIO_PinState SW23_state = HAL_GPIO_ReadPin(SW23_GPIO_Port, SW23_Pin);
    if (SW23_state == GPIO_PIN_RESET){
        ProcessAndPrintIMUData();
    }
    else {
        ProcessAndPrintINA236Data();
    }
    HAL_Delay(50);
}

/* 
CONFIG INA236 VBUS:
- Ønsker +/- 20.48mV, Config register bit 12 = 1b
- Tenker å sample på 1kHz, det betyr INA236 output registers må oppdateres hvert 1ms.
- Ønsker ingen AVG da det fort sprenger tidsbudsjett, Config register bit 11-9 = 000b, dette er default
- Config register bit 8-6 = 001b, VBUS convertion time = 204us
- Config register bit 5-3 = 001b, V SHUNT converstion time = 204us
- TOTALT 408 us converstion time som gir tid til I2C og andre ting å hente dataen.
*/

/* 
CONFIG INA236 TRIMMER:
- Ønsker +/- 20.48mV, Config register bit 12 = 1b
- Tenker å sample på 50Hz, det betyr INA236 output registers må oppdateres hvert 20ms.
- Ønsker AVG da strømmen er liten og en del støy er der, Config register bit 11-9 = 011b, dette er 64x averaging
- Config register bit 8-6 = 000b, VBUS convertion time = 140us
- Config register bit 5-3 = 000b, V SHUNT converstion time = 140us
- TOTALT 408 us converstion time som gir tid til I2C og andre ting å hente dataen.
*/

/* 
Calibration INA236 VBUS:
- Current_LSB = MAX Current/2^15 = 0.5/2^15 = 15.259 uA per bit
- SHUNT_CAL = 0.00512/(Current_LSB x Rshunt)
- SHUNT_CAL = 0.00512/(15.259 x 0.01) = 33554.4
- Deler på 4 siden jeg bruker 20.48 mV-området og ikke 81.92
- SHUNT_CAL = 8388.6 = 8389
*/

/* 
Calibration INA236 Trimmer:
- Current_LSB = MAX Current/2^15 = 0.128/2^15 = 3.90625 uA per bit
- SHUNT_CAL = 0.00512/(Current_LSB x Rshunt)
- SHUNT_CAL = 0.00512/(3.90625 x 0.01) = 131 072
- Deler på 4 siden jeg bruker 20.48 mV-området og ikke 81.92
- SHUNT_CAL = 32 768
*/