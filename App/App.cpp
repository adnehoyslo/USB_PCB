#include "app.hpp"
#include "main.h"
#include "stm32g431xx.h"
#include "stm32g4xx_hal.h"  // HAL_GetTick, HAL_Delay
#include "stm32g4xx_hal_gpio.h"
#include "stm32g4xx_hal_i2c.h"
#include "stm32g4xx_hal_tim.h"
#include "usbd_cdc_if.h"    // CDC_Transmit_FS, USBD_BUSY
#include <cstdint>
#include <cstring>          // strlen
#include <cstdio>           // sprintf
#include "BMI270.hpp"
#include "Protocol/Link.hpp"
#include "SD_CARD/SD_CARD.hpp"

extern USBD_HandleTypeDef hUsbDeviceFS;

const uint16_t INA236_TRIMMER_CAL = 32767;
const uint16_t INA236_VBUS_CAL = 8389;

INA236 INA236_VBUS(DevAddress::INA236_VBUS);
INA236 INA236_TRIMMER(DevAddress::INA236_TRIMMER);
BMI270 IMU(BMI270_DevAddress::BMI270);
static SdLogger sdLogger;
static constexpr uint32_t IMU_SAMPLE_PERIOD_MS = 2;   // 500 Hz, må samsvare med TIM7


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

// Timer Interupt callback
extern "C" void HAL_TIM_PeriodElapsedCallback(TIM_HandleTypeDef *htim)
{   
    if (htim->Instance == TIM7) {
        HAL_StatusTypeDef status = IMU.StartIMUReadDMA();
        if (status != HAL_OK) {
            IMU.dmaErrorCount++;  // bare tell, ikke gjør noe dramatisk
        }
    }
    
}

// I2C interupt callback
extern "C" void HAL_I2C_MemRxCpltCallback(I2C_HandleTypeDef *hi2c)
{
    if (hi2c->Instance == I2C2) { // bekreft det faktisk er BMI270-bussen
        IMU.OnSampleComplete(); 
    }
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

// Leser én INA236 (3 blokkerende I2C-lesinger, ca. 0.3 ms totalt) og legger resultatet i sendekøen.
static void sampleIna(INA236& dev, Protocol::Type type, uint32_t nowMs)
{
    const std::array<uint16_t, 3> raw = dev.GET_RAW_DATA();
    Link_Streamer().pushPower(type,
        raw[static_cast<uint8_t>(DataIndex::Voltage)],
        static_cast<int16_t>(raw[static_cast<uint8_t>(DataIndex::Current)]),  // strømregisteret er fortegnsbehaftet
        raw[static_cast<uint8_t>(DataIndex::Power)],
        nowMs);
}

extern "C" void App_Loop(void)
{
    const uint32_t now = HAL_GetTick();
    Protocol::Streamer& streamer = Link_Streamer();

    // IMU: hvert sample sendes videre med en gang det er lest (ingen batching, ca. 2 ms mellom samples ved 500 Hz).
    // TIM7 gir 500 Hz (prescaler 959, periode 199 ved 96 MHz); BMI270 går på 800 Hz, så hver lesing gir ferske data.
    {
        uint8_t sample[12];
        uint32_t sampleTickMs;
        for (int n = 0; n < 32 && IMU.PopSample(sample, sampleTickMs); ++n) {
            streamer.pushImuBatch(sample, 1, sampleTickMs, IMU_SAMPLE_PERIOD_MS);
        }
    }

    // Temperatur: ca. 1 Hz. TIM7 stoppes et øyeblikk så en DMA-lesing ikke starter midt i den blokkerende lesingen.
    static uint32_t nextTempMs = 0;
    if (streamer.isActive(Protocol::STREAM_IMU) && static_cast<int32_t>(now - nextTempMs) >= 0) {
        nextTempMs = now + 1000;
        int16_t rawTemp;
        HAL_NVIC_DisableIRQ(TIM7_IRQn);
        const bool ok = IMU.ReadTemperatureRaw(rawTemp);
        HAL_NVIC_EnableIRQ(TIM7_IRQn);   // et utsatt timer-avbrudd fyrer straks etterpå, ingen sample går tapt
        if (ok) streamer.pushTemp(rawTemp, now);
    }

    // INA236: VBUS 100 Hz, Trimmer 50 Hz, bare når strømmen er slått på fra PC
    static uint32_t nextVbusMs = 0;
    static uint32_t nextTrimmerMs = 0;
    if (streamer.isActive(Protocol::STREAM_VBUS) && static_cast<int32_t>(now - nextVbusMs) >= 0) {
        nextVbusMs = now + 10;
        sampleIna(INA236_VBUS, Protocol::Type::VBUS, now);
    }
    if (streamer.isActive(Protocol::STREAM_TRIMMER) && static_cast<int32_t>(now - nextTrimmerMs) >= 0) {
        nextTrimmerMs = now + 20;
        sampleIna(INA236_TRIMMER, Protocol::Type::TRIMMER, now);
    }

    sdLogger.poll(streamer, now);   // først SD (setter statusflagg), så Link (kommandoer, status, USB-sending)

    // USR_LED2 blinker (2 Hz) mens SD-filen er åpen, ellers av
    HAL_GPIO_WritePin(USR_LED2_GPIO_Port, USR_LED2_Pin,
        (sdLogger.isOpen() && ((now / 250) % 2 == 0)) ? GPIO_PIN_SET : GPIO_PIN_RESET);
    Link_Poll(now);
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