#pragma once
// C-grensesnitt mot USB-laget. Kalles fra usbd_cdc_if.c (C) og App (C++).
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

// Kalles fra CDC_Receive_FS (USB-avbrudd). Parser byte og legger gyldige kommandoer i en kø.
void Link_OnRx(const uint8_t* data, uint32_t len);

// Kalles fra main-loop: behandler køede kommandoer, sender STATUS ved behov og starter USB-sending av ventende pakker.
void Link_Poll(uint32_t nowMs);

// 1 hvis SD-logging er slått på via kommando (bit 3 i strøm-bitmasken).
int Link_SdLoggingRequested(void);

#ifdef __cplusplus
}
#endif
