#include "app.hpp"
#include "INA236/ina236.hpp"

// static INA236 powerSensor(/* I2C handle, adresse, osv. */);

extern "C" void App_Init(void)
{
    // powerSensor.init(); example
}

extern "C" void App_Loop(void)
{
    // examplefloat voltage = powerSensor.readVoltage();
    // ...
}