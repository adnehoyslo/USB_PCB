/* USER CODE BEGIN Header */
/**
 ******************************************************************************
  * @file    user_diskio.c
  * @brief   This file includes a diskio driver skeleton to be completed by the user.
  ******************************************************************************
  * @attention
  *
  * Copyright (c) 2026 STMicroelectronics.
  * All rights reserved.
  *
  * This software is licensed under terms that can be found in the LICENSE file
  * in the root directory of this software component.
  * If no LICENSE file comes with this software, it is provided AS-IS.
  *
  ******************************************************************************
  */
 /* USER CODE END Header */

#ifdef USE_OBSOLETE_USER_CODE_SECTION_0
/*
 * Warning: the user section 0 is no more in use (starting from CubeMx version 4.16.0)
 * To be suppressed in the future.
 * Kept to ensure backward compatibility with previous CubeMx versions when
 * migrating projects.
 * User code previously added there should be copied in the new user sections before
 * the section contents can be deleted.
 */
/* USER CODE BEGIN 0 */

/* USER CODE END 0 */
#endif

/* USER CODE BEGIN DECL */

/* Includes ------------------------------------------------------------------*/
#include <string.h>
#include <stdio.h>
#include "ff_gen_drv.h"
#include "spi.h"
#include "usbd_cdc_if.h"

static volatile DSTATUS Stat = STA_NOINIT;

/* Tekstutskrift fra disk-driveren havner i SAMME USB-CDC-strøm som de binære pakkene og kan blokkere opptil
   100 ms per sektor. Slå på (1) kun for feilsøking uten PC-programmet. */
#define SD_DEBUG 0
#if SD_DEBUG
static char dbgbuf[80];
#define dbgbuf2 dbgbuf
#endif
/* SD-kort kommandoer */
#define CMD0    (0)         // GO_IDLE_STATE
#define CMD8    (8)         // SEND_IF_COND
#define CMD9    (9)         // SEND_CSD
#define CMD12   (12)        // STOP_TRANSMISSION
#define CMD16   (16)        // SET_BLOCKLEN
#define CMD17   (17)        // READ_SINGLE_BLOCK
#define CMD24   (24)        // WRITE_BLOCK
#define CMD55   (55)        // APP_CMD
#define CMD58   (58)        // READ_OCR
#define ACMD41  (41)        // SD_SEND_OP_COND

static BYTE CardType = 0;   // 0=ukjent, 1=SDv1, 2=SDv2, 4=SDHC/SDXC (bitmaske)
#define CT_SD1   0x01
#define CT_SD2   0x02
#define CT_SDC   0x03
#define CT_BLOCK 0x04

/* --- Lav-nivå SPI/CS-hjelpefunksjoner --- */

static void SD_CS_Low(void)
{
    HAL_GPIO_WritePin(CS_GPIO_Port, CS_Pin, GPIO_PIN_RESET);
}

static void SD_CS_High(void)
{
    HAL_GPIO_WritePin(CS_GPIO_Port, CS_Pin, GPIO_PIN_SET);
}

static BYTE SPI_TxRxByte(BYTE data)
{
    BYTE rx = 0xFF;
    HAL_SPI_TransmitReceive(&hspi1, &data, &rx, 1, 100);
    return rx;
}

static void SPI_TxRxN(BYTE dummy, uint32_t n)
{
    while (n--) SPI_TxRxByte(dummy);
}

/* Vent til kortet svarer 0xFF (klar), med timeout */
static int SD_WaitReady(uint32_t timeout_ms)
{
    uint32_t start = HAL_GetTick();
    BYTE res;
    do {
        res = SPI_TxRxByte(0xFF);
    } while (res != 0xFF && (HAL_GetTick() - start) < timeout_ms);
    return (res == 0xFF) ? 1 : 0;
}

/* Send SD-kommando, returner R1-respons */
static BYTE SD_SendCmd(BYTE cmd, DWORD arg)
{
    BYTE crc, res;

    if (cmd & 0x80) {   // ACMD<n> er CMD55 etterfulgt av CMD<n>
        cmd &= 0x7F;
        res = SD_SendCmd(CMD55, 0);
        if (res > 1) return res;
    }

    SD_CS_High();
    SPI_TxRxByte(0xFF);
    SD_CS_Low();

    if (!SD_WaitReady(500)) return 0xFF;

    BYTE buf[6];
    buf[0] = 0x40 | cmd;
    buf[1] = (BYTE)(arg >> 24);
    buf[2] = (BYTE)(arg >> 16);
    buf[3] = (BYTE)(arg >> 8);
    buf[4] = (BYTE)arg;

    if (cmd == CMD0) crc = 0x95;
    else if (cmd == CMD8) crc = 0x87;
    else crc = 0x01;
    buf[5] = crc;

    for (int i = 0; i < 6; i++) SPI_TxRxByte(buf[i]);

    if (cmd == CMD12) SPI_TxRxByte(0xFF); // stuff byte etter CMD12

    int n = 10;
    do {
        res = SPI_TxRxByte(0xFF);
    } while ((res & 0x80) && --n);

    return res;
}

/* Bytt SPI-hastighet etter vellykket init */
static void SD_SpiSpeedUp(void)
{
    HAL_SPI_DeInit(&hspi1);
    hspi1.Init.BaudRatePrescaler = SPI_BAUDRATEPRESCALER_32; // 3 MHz ved 96MHz SYSCLK
    HAL_SPI_Init(&hspi1);
}

#if SD_DEBUG
#define SD_DBG_FMT(buf, ...) sprintf(buf, __VA_ARGS__)
static void debug_print(const char *msg)
{
    uint32_t len = strlen(msg);
    uint8_t result;
    uint32_t timeout = HAL_GetTick() + 100;

    do {
        result = CDC_Transmit_FS((uint8_t*)msg, len);
        if (result == USBD_BUSY) {
            HAL_Delay(1);
        }
    } while (result == USBD_BUSY && HAL_GetTick() < timeout);
}
#else
#define debug_print(m) ((void)0)
#define SD_DBG_FMT(...) ((void)0)
#endif

/* Ikke-blokkerende sjekk: sann når kortet ikke er opptatt med intern skriving. Brukes av SdLogger. */
int SD_IsReady(void)
{
    if (Stat & STA_NOINIT) return 0;
    SD_CS_Low();
    SPI_TxRxByte(0xFF);
    BYTE r = SPI_TxRxByte(0xFF);
    SD_CS_High();
    SPI_TxRxByte(0xFF);
    return r == 0xFF;
}
/* Private typedef -----------------------------------------------------------*/
/* Private define ------------------------------------------------------------*/

/* Private variables ---------------------------------------------------------*/
/* Disk status */

/* USER CODE END DECL */

/* Private function prototypes -----------------------------------------------*/
DSTATUS USER_initialize (BYTE pdrv);
DSTATUS USER_status (BYTE pdrv);
DRESULT USER_read (BYTE pdrv, BYTE *buff, DWORD sector, UINT count);
#if _USE_WRITE == 1
  DRESULT USER_write (BYTE pdrv, const BYTE *buff, DWORD sector, UINT count);
#endif /* _USE_WRITE == 1 */
#if _USE_IOCTL == 1
  DRESULT USER_ioctl (BYTE pdrv, BYTE cmd, void *buff);
#endif /* _USE_IOCTL == 1 */

Diskio_drvTypeDef  USER_Driver =
{
  USER_initialize,
  USER_status,
  USER_read,
#if  _USE_WRITE
  USER_write,
#endif  /* _USE_WRITE == 1 */
#if  _USE_IOCTL == 1
  USER_ioctl,
#endif /* _USE_IOCTL == 1 */
};

/* Private functions ---------------------------------------------------------*/

/**
  * @brief  Initializes a Drive
  * @param  pdrv: Physical drive number (0..)
  * @retval DSTATUS: Operation status
  */
DSTATUS USER_initialize (
	BYTE pdrv           /* Physical drive nmuber to identify the drive */
)
{
  /* USER CODE BEGIN INIT */
SD_DBG_FMT(dbgbuf, "disk_initialize KALT (pdrv=%d)\r\n", pdrv);
debug_print(dbgbuf2);

  BYTE n, cmd, ty, ocr[4];

  if (pdrv) return STA_NOINIT; // vi støtter kun ett kort (drv 0)

  SD_CS_High();
  SPI_TxRxN(0xFF, 10); // ≥74 dummy clocks med CS høy

  ty = 0;
  if (SD_SendCmd(CMD0, 0) == 1) {           // inn i idle state
      if (SD_SendCmd(CMD8, 0x1AA) == 1) {   // SDv2?
          for (n = 0; n < 4; n++) ocr[n] = SPI_TxRxByte(0xFF);
          if (ocr[2] == 0x01 && ocr[3] == 0xAA) {
              uint32_t tmr;
              for (tmr = 1000; tmr; tmr--) {
                  if (SD_SendCmd((BYTE)(0x80 | ACMD41), 0x40000000) == 0) break;
                  HAL_Delay(1);
              }
              if (tmr && SD_SendCmd(CMD58, 0) == 0) {
                  for (n = 0; n < 4; n++) ocr[n] = SPI_TxRxByte(0xFF);
                  ty = (ocr[0] & 0x40) ? (CT_SD2 | CT_BLOCK) : CT_SD2;
              }
          }
      } else {                              // SDv1 eller MMC
          if (SD_SendCmd((BYTE)(0x80 | ACMD41), 0) <= 1) {
              ty = CT_SD1;
              cmd = (BYTE)(0x80 | ACMD41);
          } else {
              ty = 0; // MMC støttes ikke her
              cmd = 0;
          }
          if (ty) {
              uint32_t tmr;
              for (tmr = 1000; tmr; tmr--) {
                  if (SD_SendCmd(cmd, 0) == 0) break;
                  HAL_Delay(1);
              }
              if (!tmr || SD_SendCmd(CMD16, 512) != 0) ty = 0;
          }
      }
  }
  CardType = ty;
  SD_CS_High();
  SPI_TxRxByte(0xFF);

  if (ty) {
      SD_SpiSpeedUp();      // OK å øke hastighet nå
      Stat &= ~STA_NOINIT;
  } else {
      Stat = STA_NOINIT;
  }

  SD_DBG_FMT(dbgbuf, "disk_initialize FERDIG: CardType=0x%02X Stat=%d\r\n", ty, Stat);
  debug_print(dbgbuf2);

  return Stat;
  /* USER CODE END INIT */
}

/**
  * @brief  Gets Disk Status
  * @param  pdrv: Physical drive number (0..)
  * @retval DSTATUS: Operation status
  */
DSTATUS USER_status (
	BYTE pdrv       /* Physical drive number to identify the drive */
)
{
  /* USER CODE BEGIN STATUS */
    
    debug_print("disk_status kalt\r\n");
    if (pdrv) return STA_NOINIT;
    return Stat;
  /* USER CODE END STATUS */
}

/**
  * @brief  Reads Sector(s)
  * @param  pdrv: Physical drive number (0..)
  * @param  *buff: Data buffer to store read data
  * @param  sector: Sector address (LBA)
  * @param  count: Number of sectors to read (1..128)
  * @retval DRESULT: Operation result
  */
DRESULT USER_read (
	BYTE pdrv,      /* Physical drive nmuber to identify the drive */
	BYTE *buff,     /* Data buffer to store read data */
	DWORD sector,   /* Sector address in LBA */
	UINT count      /* Number of sectors to read */
)
{
  /* USER CODE BEGIN READ */
    SD_DBG_FMT(dbgbuf, "disk_read: sector=%lu count=%u\r\n", (unsigned long)sector, count);
    debug_print(dbgbuf);

    if (pdrv || !count) {
        SD_DBG_FMT(dbgbuf, "  -> tidlig exit: RES_PARERR (drv/count)\r\n");
        debug_print(dbgbuf);
        return RES_PARERR;
    }
    if (Stat & STA_NOINIT) {
        SD_DBG_FMT(dbgbuf, "  -> tidlig exit: RES_NOTRDY (Stat=STA_NOINIT)\r\n");
        debug_print(dbgbuf);
        return RES_NOTRDY;
}

  if (!(CardType & CT_BLOCK)) sector *= 512; // konverter til byte-adresse hvis ikke SDHC

  if (count == 1) {
      if ((SD_SendCmd(CMD17, sector) == 0) && SD_WaitReady(200)) {
          BYTE token;
          uint32_t start = HAL_GetTick();
          do {
              token = SPI_TxRxByte(0xFF);
          } while (token == 0xFF && (HAL_GetTick() - start) < 200);

          if (token == 0xFE) {
              for (int i = 0; i < 512; i++) buff[i] = SPI_TxRxByte(0xFF);
              SPI_TxRxByte(0xFF); SPI_TxRxByte(0xFF); // CRC, ignoreres
              count = 0;
          }
      }
  }
  SD_CS_High();
  SPI_TxRxByte(0xFF);

  SD_DBG_FMT(dbgbuf, "  -> resultat: %d\r\n", count ? RES_ERROR : RES_OK);
  debug_print(dbgbuf);

  return count ? RES_ERROR : RES_OK;

  /* USER CODE END READ */
}

/**
  * @brief  Writes Sector(s)
  * @param  pdrv: Physical drive number (0..)
  * @param  *buff: Data to be written
  * @param  sector: Sector address (LBA)
  * @param  count: Number of sectors to write (1..128)
  * @retval DRESULT: Operation result
  */
#if _USE_WRITE == 1
DRESULT USER_write (
	BYTE pdrv,          /* Physical drive nmuber to identify the drive */
	const BYTE *buff,   /* Data to be written */
	DWORD sector,       /* Sector address in LBA */
	UINT count          /* Number of sectors to write */
)
{
  /* USER CODE BEGIN WRITE */
  /* USER CODE HERE */
SD_DBG_FMT(dbgbuf, "disk_write: sector=%lu count=%u\r\n", (unsigned long)sector, count);
debug_print(dbgbuf);

  if (pdrv || !count) return RES_PARERR;
  if (Stat & STA_NOINIT) return RES_NOTRDY;
  if (Stat & STA_PROTECT) return RES_WRPRT;

  if (!(CardType & CT_BLOCK)) sector *= 512;

  /* Én og én sektor (CMD24). Kortet er opptatt en stund etter hver skriving; vi venter IKKE her, men
     SD_SendCmd/CTRL_SYNC venter før neste kommando, og SdLogger hopper over runden mens kortet er opptatt. */
  while (count) {
      if (SD_SendCmd(CMD24, sector) != 0) break;
      SPI_TxRxByte(0xFE);                                  // start-token for enkeltblokk-skriving
      HAL_SPI_Transmit(&hspi1, (uint8_t*)buff, 512, 100);  // bulk i stedet for byte for byte
      while (__HAL_SPI_GET_FLAG(&hspi1, SPI_FLAG_RXNE)) {  // tøm RX-FIFO (bytene vi fikk mens vi sendte)
          volatile uint8_t d = *(__IO uint8_t*)&hspi1.Instance->DR;
          (void)d;
      }
      SPI_TxRxByte(0xFF); SPI_TxRxByte(0xFF);              // dummy CRC
      BYTE resp = SPI_TxRxByte(0xFF);
      if ((resp & 0x1F) != 0x05) break;                    // data ikke akseptert
      SD_CS_High();
      SPI_TxRxByte(0xFF);
      buff += 512;
      sector += (CardType & CT_BLOCK) ? 1 : 512;
      count--;
  }
  SD_CS_High();
  SPI_TxRxByte(0xFF);

  SD_DBG_FMT(dbgbuf, "  -> resultat: %d\r\n", count ? RES_ERROR : RES_OK);
  debug_print(dbgbuf);

return count ? RES_ERROR : RES_OK;

  return count ? RES_ERROR : RES_OK;

  /* USER CODE END WRITE */
}
#endif /* _USE_WRITE == 1 */

/**
  * @brief  I/O control operation
  * @param  pdrv: Physical drive number (0..)
  * @param  cmd: Control code
  * @param  *buff: Buffer to send/receive control data
  * @retval DRESULT: Operation result
  */
#if _USE_IOCTL == 1
DRESULT USER_ioctl (
	BYTE pdrv,      /* Physical drive nmuber (0..) */
	BYTE cmd,       /* Control code */
	void *buff      /* Buffer to send/receive control data */
)
{
  /* USER CODE BEGIN IOCTL */
  
  DRESULT res = RES_ERROR;

  if (Stat & STA_NOINIT) return RES_NOTRDY;

  switch (cmd) {
      case CTRL_SYNC:
          SD_CS_Low();
          if (SD_WaitReady(500)) res = RES_OK;
          SD_CS_High();
          break;

      case GET_SECTOR_COUNT: {
          BYTE csd[16];
          if ((SD_SendCmd(CMD9, 0) == 0) && SD_WaitReady(200)) {
              BYTE token;
              uint32_t start = HAL_GetTick();
              do { token = SPI_TxRxByte(0xFF); } while (token != 0xFE && (HAL_GetTick()-start) < 200);
              for (int i = 0; i < 16; i++) csd[i] = SPI_TxRxByte(0xFF);
              SPI_TxRxByte(0xFF); SPI_TxRxByte(0xFF);

              if ((csd[0] >> 6) == 1) { // CSD v2 (SDHC/SDXC)
                  DWORD csize = ((DWORD)(csd[7] & 0x3F) << 16) | ((DWORD)csd[8] << 8) | csd[9];
                  *(DWORD*)buff = (csize + 1) * 1024;
              } else { // CSD v1
                  DWORD csize = ((DWORD)(csd[6] & 0x03) << 10) | ((DWORD)csd[7] << 2) | (csd[8] >> 6);
                  BYTE csize_mult = ((csd[9] & 0x03) << 1) | (csd[10] >> 7);
                  BYTE read_bl_len = csd[5] & 0x0F;
                  *(DWORD*)buff = (csize + 1) * (1 << (csize_mult + 2)) * (1 << (read_bl_len - 9));
              }
              res = RES_OK;
          }
          SD_CS_High();
          SPI_TxRxByte(0xFF);
          break;
      }

      case GET_SECTOR_SIZE:
          *(WORD*)buff = 512;
          res = RES_OK;
          break;

      case GET_BLOCK_SIZE:
          *(DWORD*)buff = 1;
          res = RES_OK;
          break;

      default:
          res = RES_PARERR;
  }

  return res;
  /* USER CODE END IOCTL */
}
#endif /* _USE_IOCTL == 1 */

