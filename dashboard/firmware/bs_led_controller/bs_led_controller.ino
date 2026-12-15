// BASE-STATION ESP32: one LED, controlled over Wi-Fi by the dashboard backend.
//   GET /led?state=on|blink|off   -> sets the LED, replies with status JSON
//   GET /status                   -> replies with status JSON (does not change the LED)
// LED meaning: ON = serving base station, BLINK = target being prepared, OFF = inactive.
// Fail-safe: if no /led command arrives for 5 s (dashboard stopped or crashed) the LED switches OFF.
// Flash one board per base station, changing only BS_NAME. Open Serial Monitor (115200) to read the IP address,
// then type that address into the dashboard Settings.
#include <WiFi.h>
#include <WebServer.h>

const char* WIFI_SSID = "YOUR_WIFI_NAME";
const char* WIFI_PASS = "YOUR_WIFI_PASSWORD";
const char* BS_NAME   = "BS1";        // BS1, BS2 or BS3
const int   LED_PIN   = 2;            // GPIO2 = on-board LED on most ESP32 dev boards; use your external LED pin if different
const unsigned long WATCHDOG_MS = 5000;

WebServer server(80);
String ledState = "off";
unsigned long lastCmd = 0;

void sendStatus() {
  String j = String("{\"id\":\"") + BS_NAME + "\",\"led\":\"" + ledState + "\",\"rssi\":" + WiFi.RSSI() +
             ",\"uptime_ms\":" + millis() + "}";
  server.send(200, "application/json", j);
}

void handleLed() {
  String s = server.arg("state");
  if (s == "on" || s == "blink" || s == "off") {
    ledState = s;
    lastCmd = millis();
  } else {
    server.send(400, "application/json", "{\"error\":\"state must be on, blink or off\"}");
    return;
  }
  sendStatus();
}

void setup() {
  Serial.begin(115200);
  pinMode(LED_PIN, OUTPUT);
  digitalWrite(LED_PIN, LOW);
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  Serial.print("Connecting");
  while (WiFi.status() != WL_CONNECTED) { delay(400); Serial.print("."); }
  Serial.println();
  Serial.print(BS_NAME); Serial.print(" ready. IP address: "); Serial.println(WiFi.localIP());
  server.on("/led", handleLed);
  server.on("/status", sendStatus);
  server.begin();
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) { WiFi.reconnect(); delay(1000); }   // survive router restarts
  server.handleClient();
  if (ledState != "off" && millis() - lastCmd > WATCHDOG_MS) ledState = "off";   // fail-safe
  if (ledState == "on") digitalWrite(LED_PIN, HIGH);
  else if (ledState == "blink") digitalWrite(LED_PIN, (millis() / 400) % 2);
  else digitalWrite(LED_PIN, LOW);
}
