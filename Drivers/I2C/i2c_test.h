#ifndef I2C_TEST_H
#define I2C_TEST_H

#include "main.h"

HAL_StatusTypeDef I2C_WriteRegister(
    I2C_HandleTypeDef *hi2c,
    uint8_t device_address,
    uint8_t register_address,
    uint8_t *data,
    uint16_t length
);

HAL_StatusTypeDef I2C_ReadRegister(
    I2C_HandleTypeDef *hi2c,
    uint8_t device_address,
    uint8_t register_address,
    uint8_t *data,
    uint16_t length
);

HAL_StatusTypeDef I2C_CheckDevice(
    I2C_HandleTypeDef *hi2c,
    uint8_t device_address
);


#endif