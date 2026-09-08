#include "i2c_test.h"

HAL_StatusTypeDef I2C_WriteRegister(
    I2C_HandleTypeDef *hi2c,
    uint8_t device_address,
    uint8_t register_address,
    uint8_t *data,
    uint16_t length
)
{
    return HAL_I2C_Mem_Write(
        hi2c,
        device_address << 1,
        register_address,
        I2C_MEMADD_SIZE_8BIT,
        data,
        length,
        HAL_MAX_DELAY
    );
}


HAL_StatusTypeDef I2C_ReadRegister(
    I2C_HandleTypeDef *hi2c,
    uint8_t device_address,
    uint8_t register_address,
    uint8_t *data,
    uint16_t length
)
{
    return HAL_I2C_Mem_Read(
        hi2c,
        device_address << 1,
        register_address,
        I2C_MEMADD_SIZE_8BIT,
        data,
        length,
        HAL_MAX_DELAY
    );
}


HAL_StatusTypeDef I2C_CheckDevice(
    I2C_HandleTypeDef *hi2c,
    uint8_t device_address
)
{
    return HAL_I2C_IsDeviceReady(
        hi2c,
        device_address << 1,
        3,
        100
    );
}
