// CAR ESP32: reads the N20 wheel encoder and prints CSV lines t_ms,counts,distance_m,speed_mps at 10 Hz.
// This is the exact format the dashboard backend expects (same sketch as the encoder test, no changes needed).
// ESP32 + N20 quadrature encoder test
// Wiring (motor wires NOT connected to the ESP32 in this test):
//   Encoder VCC -> 3V3, GND -> GND, C1 (A) -> GPIO32, C2 (B) -> GPIO33

const int PIN_A = 32;
const int PIN_B = 33;

// ---- Calibrate these two (see steps) ----
float COUNTS_PER_WHEEL_REV = 1000.0;   // measured: counts for one full wheel turn
float WHEEL_DIAMETER_MM    = 43.0;     // measured with a ruler / calipers
// -----------------------------------------

volatile long count = 0;
volatile uint8_t prevState = 0;
const int8_t LUT[16] = {0, 1, -1, 0, -1, 0, 0, 1, 1, 0, 0, -1, 0, -1, 1, 0};

void IRAM_ATTR onEdge() {
  uint8_t cur = (digitalRead(PIN_A) << 1) | digitalRead(PIN_B);
  count += LUT[(prevState << 2) | cur];
  prevState = cur;
}

unsigned long lastMs = 0;
long lastCount = 0;

void setup() {
  Serial.begin(115200);
  pinMode(PIN_A, INPUT_PULLUP);
  pinMode(PIN_B, INPUT_PULLUP);
  prevState = (digitalRead(PIN_A) << 1) | digitalRead(PIN_B);
  attachInterrupt(digitalPinToInterrupt(PIN_A), onEdge, CHANGE);
  attachInterrupt(digitalPinToInterrupt(PIN_B), onEdge, CHANGE);
  Serial.println("t_ms,counts,distance_m,speed_mps");
}

void loop() {
  unsigned long now = millis();
  if (now - lastMs >= 100) {
    long c = count;
    float dt = (now - lastMs) / 1000.0;
    float circumference_m = 3.14159265 * WHEEL_DIAMETER_MM / 1000.0;
    float distance_m = (c / COUNTS_PER_WHEEL_REV) * circumference_m;
    float speed_mps = ((c - lastCount) / COUNTS_PER_WHEEL_REV) * circumference_m / dt;
    Serial.print(now); Serial.print(",");
    Serial.print(c); Serial.print(",");
    Serial.print(distance_m, 3); Serial.print(",");
    Serial.println(speed_mps, 3);
    lastMs = now;
    lastCount = c;
  }
}
