/* Parity and CRCs, written as the bitwise LFSR so the code reads like the
 * hardware: shift a bit in, XOR the polynomial when the bit leaving the
 * register differs from the data bit. Slow but small; a table version is
 * an easy swap if the dump rate ever matters. */
#include "embedtrace.h"

uint8_t et_parity8(uint8_t b)
{
    b ^= (uint8_t)(b >> 4);   /* XOR tree: 8 -> 4 -> 2 -> 1 */
    b ^= (uint8_t)(b >> 2);
    b ^= (uint8_t)(b >> 1);
    return b & 1u;
}

uint8_t et_crc8(const uint8_t *data, size_t n)
{
    uint8_t crc = 0x00;
    for (size_t i = 0; i < n; ++i) {
        crc ^= data[i];
        for (int bit = 0; bit < 8; ++bit)
        {
            const uint8_t shifted = (uint8_t)(crc << 1);
            crc = (crc & 0x80u) ? (uint8_t)(shifted ^ (uint8_t)0x07) : shifted;
        }
    }
    return crc;
}

uint16_t et_crc16(const uint8_t *data, size_t n)
{
    uint16_t crc = 0xFFFFu;
    for (size_t i = 0; i < n; ++i) {
        crc ^= (uint16_t)((uint16_t)data[i] << 8);
        for (int bit = 0; bit < 8; ++bit)
        {
            const uint16_t shifted = (uint16_t)(crc << 1);
            crc = (crc & 0x8000u) ? (uint16_t)(shifted ^ (uint16_t)0x1021) : shifted;
        }
    }
    return crc;
}
