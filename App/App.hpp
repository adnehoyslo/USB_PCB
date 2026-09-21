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

void App_Init(void);
void App_Loop(void);

#ifdef __cplusplus
}
#endif