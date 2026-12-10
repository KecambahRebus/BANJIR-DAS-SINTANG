#include "wokwi-api.h"
#include <stdio.h>
#include <stdlib.h>

typedef struct {
  pin_t pin_out;
  uint32_t rain_attr;
  timer_t timer;
  bool pulsing;
} chip_state_t;

static void chip_timer_event(void *user_data) {
  chip_state_t *chip = (chip_state_t *)user_data;
  uint32_t rain_rate = attr_read(chip->rain_attr);

  if (chip->pulsing) {
    pin_write(chip->pin_out, HIGH);
    chip->pulsing = false;

    if (rain_rate == 0) {
      timer_start(chip->timer, 500000, false);
      return;
    }
    uint64_t interval_us = 1008000000ULL / rain_rate;
    uint64_t wait_us = (interval_us > 60000) ? (interval_us - 50000) : 50000;
    timer_start(chip->timer, wait_us, false);
  } else {
    if (rain_rate == 0) {
      pin_write(chip->pin_out, HIGH);
      timer_start(chip->timer, 500000, false);
      return;
    }
    pin_write(chip->pin_out, LOW);
    chip->pulsing = true;
    timer_start(chip->timer, 50000, false);
  }
}

void chip_init(void) {
  chip_state_t *chip = malloc(sizeof(chip_state_t));
  chip->pin_out = pin_init("OUT", OUTPUT);
  pin_write(chip->pin_out, HIGH);
  chip->rain_attr = attr_init("rainRate", 0);
  chip->pulsing = false;

  const timer_config_t timer_cfg = {
    .callback = chip_timer_event,
    .user_data = chip,
  };
  chip->timer = timer_init(&timer_cfg);
  timer_start(chip->timer, 500000, false);
}