// TOWER CONTROLLER: ONE ESP32 drives the LEDs of all three base stations (BS1, BS2, BS3).
//   GET /leds?s=on,blink,off   -> sets BS1,BS2,BS3 (in that order), replies with status JSON
//   GET /status                -> replies with status JSON (does not change the LEDs)
//   GET /led?bs=2&state=blink  -> sets one LED (bs = 1..3), handy for testing from a browser
// LED meaning: ON = serving base station, BLINK = target being prepared (pre-connect), OFF = inactive.
// Fail-safe: if no command arrives for 5 s (dashboard stopped or crashed) all LEDs switch OFF.
//
// WIRING (each LED needs its own 220-330 ohm resistor):
//   GPIO18 -> resistor -> LED (long leg)  -> LED short leg -> GND     = BS1
//   GPIO19 -> resistor -> LED (long leg)  -> LED short leg -> GND     = BS2
//   GPIO21 -> resistor -> LED (long leg)  -> LED short leg -> GND     = BS3 (optional, add a third LED later)
// Power the ESP32 from USB. Type the IP address printed in the Serial Monitor into ALL THREE
// base-station address fields of the dashboard Settings (the same address three times).
#include <WiFi.h>
#include <WebServer.h>

const char* WIFI_SSID = "YOUR_WIFI_NAME";        // must be the SAME network as the laptop and the car
const char* WIFI_PASS = "YOUR_WIFI_PASSWORD";    // 2.4 GHz only
const int LED_PINS[3] = {18, 19, 21};   // BS1=GPIO18, BS2=GPIO19, BS3=GPIO21 (BS3 LED not wired yet)
const unsigned long WATCHDOG_MS = 5000;

WebServer server(80);
String state[3] = {"off", "off", "off"};
unsigned long lastCmd = 0;

bool validState(const String& s) { return s == "on" || s == "blink" || s == "off"; }

void sendStatus() {
  String j = "{\"id\":\"tower\",\"leds\":[\"" + state[0] + "\",\"" + state[1] + "\",\"" + state[2] +
             "\"],\"rssi\":" + String(WiFi.RSSI()) + ",\"uptime_ms\":" + String(millis()) + "}";
  server.send(200, "application/json", j);
}

void handleLeds() {            // /leds?s=on,blink,off
  String csv = server.arg("s");
  String parts[3];
  int idx = 0, start = 0;
  for (int i = 0; i <= (int)csv.length() && idx < 3; i++) {
    if (i == (int)csv.length() || csv[i] == ',') { parts[idx++] = csv.substring(start, i); start = i + 1; }
  }
  if (idx != 3 || !validState(parts[0]) || !validState(parts[1]) || !validState(parts[2])) {
    server.send(400, "application/json", "{\"error\":\"use /leds?s=on,blink,off (three states, each on, blink or off)\"}");
    return;
  }
  for (int i = 0; i < 3; i++) state[i] = parts[i];
  lastCmd = millis();
  sendStatus();
}

void handleLed() {             // /led?bs=2&state=blink
  int bs = server.arg("bs").toInt();
  String s = server.arg("state");
  if (bs < 1 || bs > 3 || !validState(s)) {
    server.send(400, "application/json", "{\"error\":\"use /led?bs=1..3&state=on|blink|off\"}");
    return;
  }
  state[bs - 1] = s;
  lastCmd = millis();
  sendStatus();
}

void setup() {
  Serial.begin(115200);
  for (int i = 0; i < 3; i++) { pinMode(LED_PINS[i], OUTPUT); digitalWrite(LED_PINS[i], LOW); }
  // wiring check: light BS1, BS2, BS3 one after another
  for (int i = 0; i < 3; i++) { digitalWrite(LED_PINS[i], HIGH); delay(400); digitalWrite(LED_PINS[i], LOW); }

  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  Serial.print("Connecting to "); Serial.print(WIFI_SSID);
  while (WiFi.status() != WL_CONNECTED) { delay(400); Serial.print("."); }
  Serial.println();
  Serial.print("Tower controller ready. IP address: "); Serial.println(WiFi.localIP());
  Serial.println("Put this address in all three base-station fields of the dashboard Settings.");

  server.on("/leds", handleLeds);
  server.on("/led", handleLed);
  server.on("/status", sendStatus);
  server.begin();
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) { WiFi.reconnect(); delay(1000); }   // survive router restarts
  server.handleClient();
  if (millis() - lastCmd > WATCHDOG_MS) { for (int i = 0; i < 3; i++) state[i] = "off"; }   // fail-safe
  for (int i = 0; i < 3; i++) {
    if (state[i] == "on") digitalWrite(LED_PINS[i], HIGH);
    else if (state[i] == "blink") digitalWrite(LED_PINS[i], (millis() / 400) % 2);
    else digitalWrite(LED_PINS[i], LOW);
  }
}
