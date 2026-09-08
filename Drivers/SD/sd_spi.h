#ifndef SD_SPI_H
#define SD_SPI_H

#include "main.h"
#include <stdint.h>

HAL_StatusTypeDef SD_Init(void);

HAL_StatusTypeDef SD_ReadBlocks(
    uint8_t *buffer,
    uint32_t sector,
    uint32_t count
);

HAL_StatusTypeDef SD_WriteBlocks(
    const uint8_t *buffer,
    uint32_t sector,
    uint32_t count
);

uint8_t SD_IsInitialized(void);

uint8_t SD_GetCardType(void);

#endif

