#pragma once

#ifdef __cplusplus
#include "INA236/INA236.hpp"

extern const uint16_t INA236_TRIMMER_CAL;
extern const uint16_t INA236_VBUS_CAL;
extern INA236 INA236_VBUS;
extern INA236 INA236_TRIMMER;
#endif

#ifdef __cplusplus
extern "C" {
#endif

void debug_print(const char *msg);
void ProcessAndPrintIMUData(void);
void ProcessAndPrintINA236Data(void);

void HAL_TIM_PeriodElapsedCallback(TIM_HandleTypeDef *htim);
void HAL_I2C_MemRxCpltCallback(I2C_HandleTypeDef *hi2c);

void App_Init(void);
void App_Loop(void);

#ifdef __cplusplus
}
#endif