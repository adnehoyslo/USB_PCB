#define SD_CS_PORT GPIOB
#define SD_CS_PIN  GPIO_PIN_0

/* USER CODE BEGIN Header */
/**
 ******************************************************************************
 * @file    sd_spi.c
 * @brief   Simple SD card SPI driver for STM32 + FatFs
 ******************************************************************************
 */

#include "sd_spi.h"
#include "main.h"
#include "stm32g4xx_hal_spi.h"
#include <string.h>

extern SPI_HandleTypeDef hspi1;

/* -------------------------------------------------------------------------- */
/* Configuration                                                              */
/* -------------------------------------------------------------------------- */

#define SD_CS_PORT              GPIOB
#define SD_CS_PIN               GPIO_PIN_0

#define SD_BLOCK_SIZE           512U

#define SD_SPI_TIMEOUT          100U
#define SD_READ_TIMEOUT         500U
#define SD_WRITE_TIMEOUT        500U
#define SD_INIT_TIMEOUT         2000U

/* -------------------------------------------------------------------------- */
/* SD commands                                                                */
/* -------------------------------------------------------------------------- */

#define CMD0                    0
#define CMD8                    8
#define CMD9                    9
#define CMD12                   12
#define CMD13                   13
#define CMD16                   16
#define CMD17                   17
#define CMD18                   18
#define CMD24                   24
#define CMD25                   25
#define CMD55                   55
#define CMD58                   58

#define ACMD41                  41

/* -------------------------------------------------------------------------- */
/* SD response / tokens                                                       */
/* -------------------------------------------------------------------------- */

#define SD_R1_IDLE              0x01
#define SD_R1_READY             0x00

#define SD_DATA_TOKEN           0xFE
#define SD_DATA_ACCEPTED        0x05

#define SD_WRITE_BUSY           0x00

/* -------------------------------------------------------------------------- */
/* Card type                                                                  */
/* -------------------------------------------------------------------------- */

#define SD_TYPE_UNKNOWN         0x00
#define SD_TYPE_SD1             0x01
#define SD_TYPE_SD2             0x02
#define SD_TYPE_SDHC            0x04

/* -------------------------------------------------------------------------- */
/* Private variables                                                          */
/* -------------------------------------------------------------------------- */

static uint8_t sd_card_type = SD_TYPE_UNKNOWN;
static uint8_t sd_initialized = 0;

/* -------------------------------------------------------------------------- */
/* Private functions                                                          */
/* -------------------------------------------------------------------------- */

static void SD_CS_Low(void)
{
    HAL_GPIO_WritePin(
        SD_CS_PORT,
        SD_CS_PIN,
        GPIO_PIN_RESET
    );
}


static void SD_CS_High(void)
{
    HAL_GPIO_WritePin(
        SD_CS_PORT,
        SD_CS_PIN,
        GPIO_PIN_SET
    );
}


static uint8_t SD_SPI_TxRx(uint8_t data)
{
    uint8_t rx = 0;

    HAL_SPI_TransmitReceive(
        &hspi1,
        &data,
        &rx,
        1,
        SD_SPI_TIMEOUT
    );

    return rx;
}


static void SD_SPI_Clock(uint32_t count)
{
    uint8_t dummy = 0xFF;

    for (uint32_t i = 0; i < count; i++)
    {
        HAL_SPI_Transmit(
            &hspi1,
            &dummy,
            1,
            SD_SPI_TIMEOUT
        );
    }
}


static uint8_t SD_WaitReady(uint32_t timeout)
{
    uint32_t start = HAL_GetTick();

    while ((HAL_GetTick() - start) < timeout)
    {
        if (SD_SPI_TxRx(0xFF) == 0xFF)
        {
            return 1;
        }
    }

    return 0;
}


static uint8_t SD_WaitResponse(void)
{
    uint8_t response;
    uint32_t timeout = 1000;

    do
    {
        response = SD_SPI_TxRx(0xFF);

        timeout--;

        if (timeout == 0)
        {
            return 0xFF;
        }

    } while (response == 0xFF);

    return response;
}


static uint8_t SD_SendCommand(
    uint8_t command,
    uint32_t argument,
    uint8_t crc
)
{
    uint8_t response;

    /* Make sure card is ready */
    if (!SD_WaitReady(100))
    {
        return 0xFF;
    }

    /* Command packet */
    SD_SPI_TxRx(0x40 | command);

    SD_SPI_TxRx((uint8_t)(argument >> 24));
    SD_SPI_TxRx((uint8_t)(argument >> 16));
    SD_SPI_TxRx((uint8_t)(argument >> 8));
    SD_SPI_TxRx((uint8_t)(argument));

    SD_SPI_TxRx(crc | 0x01);

    /* Wait for R1 response */
    for (uint32_t i = 0; i < 10; i++)
    {
        response = SD_SPI_TxRx(0xFF);

        if ((response & 0x80) == 0)
        {
            return response;
        }
    }

    return 0xFF;
}


static uint8_t SD_SendAppCommand(
    uint8_t command,
    uint32_t argument
)
{
    uint8_t response;

    response = SD_SendCommand(
        CMD55,
        0,
        0x01
    );

    if (response > 0x01)
    {
        return response;
    }

    return SD_SendCommand(
        command,
        argument,
        0x01
    );
}


static void SD_Select(void)
{
    SD_CS_Low();

    /*
     * Give the card some clocks after CS goes low.
     */
    SD_SPI_TxRx(0xFF);
}


static void SD_Deselect(void)
{
    SD_CS_High();

    /*
     * Extra clock after CS goes high.
     */
    SD_SPI_TxRx(0xFF);
}


/* -------------------------------------------------------------------------- */
/* Public functions                                                           */
/* -------------------------------------------------------------------------- */

HAL_StatusTypeDef SD_Init(void)
{
    uint8_t response;
    uint8_t ocr[4];

    uint32_t start_time;

    sd_initialized = 0;
    sd_card_type = SD_TYPE_UNKNOWN;

    /*
     * CS must be HIGH while initializing the card.
     */
    SD_CS_High();

    /*
     * The SD card must initially see at least 74 clock cycles
     * with CS HIGH and MOSI HIGH.
     *
     * 10 x 8 = 80 clocks.
     */
    SD_SPI_Clock(10);

    /*
     * Select card.
     */
    SD_Select();

    /*
     * CMD0
     *
     * Put card into SPI idle state.
     */
    response = SD_SendCommand(
        CMD0,
        0,
        0x95
    );

    if (response != SD_R1_IDLE)
    {
        SD_Deselect();
        return HAL_ERROR;
    }

    /*
     * CMD8
     *
     * Check whether this is an SD version 2 card.
     */
    response = SD_SendCommand(
        CMD8,
        0x000001AA,
        0x87
    );

    if (response == SD_R1_IDLE)
    {
        /*
         * SD v2 card.
         *
         * Read R7 response:
         *
         * [31:24] R1 already received
         * [23:16]
         * [15:8]
         * [7:0] = 0xAA
         */
        ocr[0] = SD_SPI_TxRx(0xFF);
        ocr[1] = SD_SPI_TxRx(0xFF);
        ocr[2] = SD_SPI_TxRx(0xFF);
        ocr[3] = SD_SPI_TxRx(0xFF);

        /*
         * Check voltage range and test pattern.
         */
        if ((ocr[2] != 0x01) || (ocr[3] != 0xAA))
        {
            SD_Deselect();
            return HAL_ERROR;
        }

        sd_card_type = SD_TYPE_SD2;

        /*
         * ACMD41 with HCS bit set.
         */
        start_time = HAL_GetTick();

        do
        {
            response = SD_SendAppCommand(
                ACMD41,
                0x40000000
            );

            if (response == SD_R1_READY)
            {
                break;
            }

            HAL_Delay(10);

        } while ((HAL_GetTick() - start_time) < SD_INIT_TIMEOUT);

        if (response != SD_R1_READY)
        {
            SD_Deselect();
            return HAL_TIMEOUT;
        }

        /*
         * CMD58
         *
         * Read OCR and determine whether this is SDHC/SDXC.
         */
        response = SD_SendCommand(
            CMD58,
            0,
            0x01
        );

        if (response != SD_R1_READY)
        {
            SD_Deselect();
            return HAL_ERROR;
        }

        ocr[0] = SD_SPI_TxRx(0xFF);
        ocr[1] = SD_SPI_TxRx(0xFF);
        ocr[2] = SD_SPI_TxRx(0xFF);
        ocr[3] = SD_SPI_TxRx(0xFF);

        /*
         * CCS bit = bit 30.
         */
        if (ocr[0] & 0x40)
        {
            sd_card_type = SD_TYPE_SDHC;
        }
    }
    else
    {
        /*
         * SD v1 card.
         *
         * We already know CMD8 was not accepted.
         */
        sd_card_type = SD_TYPE_SD1;

        start_time = HAL_GetTick();

        do
        {
            response = SD_SendAppCommand(
                ACMD41,
                0
            );

            if (response == SD_R1_READY)
            {
                break;
            }

            HAL_Delay(10);

        } while ((HAL_GetTick() - start_time) < SD_INIT_TIMEOUT);

        if (response != SD_R1_READY)
        {
            SD_Deselect();
            return HAL_TIMEOUT;
        }

        /*
         * For SDSC cards, use 512-byte blocks.
         */
        response = SD_SendCommand(
            CMD16,
            SD_BLOCK_SIZE,
            0x01
        );

        if (response != SD_R1_READY)
        {
            SD_Deselect();
            return HAL_ERROR;
        }
    }

    /*
     * Card initialization successful.
     */
    SD_Deselect();

    /*
     * Give card some extra clocks.
     */
    SD_SPI_Clock(2);

    sd_initialized = 1;

    return HAL_OK;
}


/* -------------------------------------------------------------------------- */
/* Read blocks                                                                */
/* -------------------------------------------------------------------------- */

HAL_StatusTypeDef SD_ReadBlocks(
    uint8_t *buffer,
    uint32_t sector,
    uint32_t count
)
{
    if ((buffer == NULL) || (count == 0))
    {
        return HAL_ERROR;
    }

    if (!sd_initialized)
    {
        return HAL_ERROR;
    }

    for (uint32_t block = 0; block < count; block++)
    {
        uint32_t address;

        /*
         * SDHC/SDXC use block addressing.
         *
         * SDSC uses byte addressing.
         */
        if (sd_card_type == SD_TYPE_SDHC)
        {
            address = sector + block;
        }
        else
        {
            address = (sector + block) * SD_BLOCK_SIZE;
        }

        SD_Select();

        /*
         * CMD17 = READ_SINGLE_BLOCK
         */
        uint8_t response = SD_SendCommand(
            CMD17,
            address,
            0x01
        );

        if (response != SD_R1_READY)
        {
            SD_Deselect();
            return HAL_ERROR;
        }

        /*
         * Wait for data token.
         */
        uint32_t start_time = HAL_GetTick();

        uint8_t token;

        do
        {
            token = SD_SPI_TxRx(0xFF);

        } while (
            (token == 0xFF) &&
            ((HAL_GetTick() - start_time) < SD_READ_TIMEOUT)
        );

        if (token != SD_DATA_TOKEN)
        {
            SD_Deselect();
            return HAL_ERROR;
        }

        /*
         * Read 512 bytes.
         */
        for (uint32_t i = 0; i < SD_BLOCK_SIZE; i++)
        {
            buffer[
                block * SD_BLOCK_SIZE + i
            ] = SD_SPI_TxRx(0xFF);
        }

        /*
         * Read CRC bytes.
         *
         * CRC is normally disabled in SPI mode, but the card still
         * sends two CRC bytes.
         */
        SD_SPI_TxRx(0xFF);
        SD_SPI_TxRx(0xFF);

        SD_Deselect();
    }

    return HAL_OK;
}


/* -------------------------------------------------------------------------- */
/* Write blocks                                                               */
/* -------------------------------------------------------------------------- */

HAL_StatusTypeDef SD_WriteBlocks(
    const uint8_t *buffer,
    uint32_t sector,
    uint32_t count
)
{
    if ((buffer == NULL) || (count == 0))
    {
        return HAL_ERROR;
    }

    if (!sd_initialized)
    {
        return HAL_ERROR;
    }

    for (uint32_t block = 0; block < count; block++)
    {
        uint32_t address;

        /*
         * SDHC/SDXC use block addressing.
         *
         * SDSC uses byte addressing.
         */
        if (sd_card_type == SD_TYPE_SDHC)
        {
            address = sector + block;
        }
        else
        {
            address = (sector + block) * SD_BLOCK_SIZE;
        }

        SD_Select();

        /*
         * CMD24 = WRITE_SINGLE_BLOCK
         */
        uint8_t response = SD_SendCommand(
            CMD24,
            address,
            0x01
        );

        if (response != SD_R1_READY)
        {
            SD_Deselect();
            return HAL_ERROR;
        }

        /*
         * Send data token.
         */
        SD_SPI_TxRx(SD_DATA_TOKEN);

        /*
         * Send 512 bytes.
         */
        for (uint32_t i = 0; i < SD_BLOCK_SIZE; i++)
        {
            SD_SPI_TxRx(
                buffer[
                    block * SD_BLOCK_SIZE + i
                ]
            );
        }

        /*
         * Send dummy CRC.
         */
        SD_SPI_TxRx(0xFF);
        SD_SPI_TxRx(0xFF);

        /*
         * Read data response token.
         */
        response = SD_SPI_TxRx(0xFF);

        if ((response & 0x1F) != SD_DATA_ACCEPTED)
        {
            SD_Deselect();
            return HAL_ERROR;
        }

        /*
         * Wait until card has finished programming.
         */
        if (!SD_WaitReady(SD_WRITE_TIMEOUT))
        {
            SD_Deselect();
            return HAL_TIMEOUT;
        }

        SD_Deselect();
    }

    return HAL_OK;
}


/* -------------------------------------------------------------------------- */
/* Card status                                                                */
/* -------------------------------------------------------------------------- */

uint8_t SD_IsInitialized(void)
{
    return sd_initialized;
}


/* -------------------------------------------------------------------------- */
/* Card type                                                                  */
/* -------------------------------------------------------------------------- */

uint8_t SD_GetCardType(void)
{
    return sd_card_type;
}