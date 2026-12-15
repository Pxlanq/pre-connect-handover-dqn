// Car Wi-Fi dashboard: ESP32 + TB6612FNG + 2 N20 motors with encoders.
// The ESP32 joins YOUR Wi-Fi (put your name and password below). The Serial Monitor
// prints its address; open that address in a browser on a phone/laptop on the SAME Wi-Fi.
// If it cannot join within 15 s it creates its own network "CarControl" (open http://192.168.4.1).
//
// Motor power (VM): external supply, 6.0V max. ESP32 on USB or its own 5V. Grounds common.
// TB6612: VCC->3V3, STBY=21, AIN1=26, AIN2=27, PWMA=25, BIN1=18, BIN2=19, PWMB=23
// Encoder 1: C1->GPIO33, C2->GPIO32   Encoder 2: C1->GPIO35, C2->GPIO34
#include <WiFi.h>
#include <WebServer.h>
#include <ESPmDNS.h>

// ---- PUT YOUR WI-FI HERE (2.4 GHz networks only; ESP32 cannot use 5 GHz) ----
const char* WIFI_SSID = "YOUR_WIFI_NAME";
const char* WIFI_PASS = "YOUR_WIFI_PASSWORD";

// ---- fallback network created by the ESP32 if your Wi-Fi is not reachable ----
const char* AP_SSID = "CarControl";
const char* AP_PASS = "12345678";   // at least 8 characters

// Motor A = LEFT wheel, motor B = RIGHT wheel.
// If left/right are swapped set SWAP_SIDES = true. If a wheel spins backward, flip its INVERT flag.
const bool SWAP_SIDES = false;
const bool INVERT_A = false;
const bool INVERT_B = false;

// ---- CALIBRATION: the dashboard needs these to turn encoder counts into distance and speed ----
// 0 means "not calibrated yet": the dashboard will refuse Live mode until you set both.
//  COUNTS_PER_WHEEL_REV: turn a wheel BY HAND exactly 5 turns, read the encoder 1 count on the
//                        page, divide by 5.   WHEEL_DIAMETER_MM: measure with a ruler.
const float COUNTS_PER_WHEEL_REV = 2118.2;   // measured: 10591 counts for 5 turns
const float WHEEL_DIAMETER_MM    = 43;   // your wheel, approx. measured
const int   DIST_SIGN = -1;     // set to -1 if encoder 1 counts DOWN when the car drives forward

const int STBY = 21;
const int AIN1 = 26, AIN2 = 27, PWMA = 25;
const int BIN1 = 18, BIN2 = 19, PWMB = 23;
const int ENC1_A = 33, ENC1_B = 32;
const int ENC2_A = 35, ENC2_B = 34;

const int PWM_FREQ = 20000;
const int PWM_RES  = 8;
const unsigned long WATCHDOG_MS = 600;  // stop if no command for this long

WebServer server(80);

volatile long counts1 = 0, counts2 = 0;
void IRAM_ATTR onEncoder1() {
  if (digitalRead(ENC1_A) == digitalRead(ENC1_B)) counts1++; else counts1--;
}
void IRAM_ATTR onEncoder2() {
  if (digitalRead(ENC2_A) == digitalRead(ENC2_B)) counts2++; else counts2--;
}

void pwmSetup(int pin, int channel) {
#if ESP_ARDUINO_VERSION_MAJOR >= 3
  ledcAttach(pin, PWM_FREQ, PWM_RES);
#else
  ledcSetup(channel, PWM_FREQ, PWM_RES);
  ledcAttachPin(pin, channel);
#endif
}
void pwmWrite(int pin, int channel, int duty) {
#if ESP_ARDUINO_VERSION_MAJOR >= 3
  ledcWrite(pin, duty);
#else
  ledcWrite(channel, duty);
#endif
}

void motorA(int speed) {
  if (INVERT_A) speed = -speed;
  digitalWrite(AIN1, speed > 0);
  digitalWrite(AIN2, speed < 0);
  pwmWrite(PWMA, 0, abs(speed));
}
void motorB(int speed) {
  if (INVERT_B) speed = -speed;
  digitalWrite(BIN1, speed > 0);
  digitalWrite(BIN2, speed < 0);
  pwmWrite(PWMB, 1, abs(speed));
}
void drive(int left, int right) {
  if (SWAP_SIDES) { int t = left; left = right; right = t; }
  motorA(left);
  motorB(right);
}

String curCmd = "stop";
int curSpeed = 150;
unsigned long lastCmd = 0;

const char PAGE[] PROGMEM = R"HTML(
<!DOCTYPE html>
<html><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,user-scalable=no">
<title>Car Control</title>
<style>
  body{margin:0;background:#0b0b0f;color:#e8e6df;font-family:system-ui,sans-serif;text-align:center;
       -webkit-user-select:none;user-select:none;touch-action:none}
  h1{font-size:18px;color:#d6b872;margin:14px 0 4px;letter-spacing:.5px}
  .sub{font-size:12px;color:#8a8a93;margin-bottom:10px}
  .pad{display:grid;grid-template-columns:repeat(3,92px);gap:10px;justify-content:center;margin:14px auto}
  button{height:80px;border-radius:14px;border:1px solid #2a2a33;background:#17171d;color:#e8e6df;
         font-size:15px;touch-action:none}
  button:active,button.on{background:#d6b872;color:#111}
  .stop{background:#7a1f1f;border-color:#a33;color:#fff;font-weight:700}
  .stop:active{background:#e03a3a}
  .row{margin:10px auto;width:300px}
  input[type=range]{width:100%}
  .card{display:inline-block;margin:6px;padding:10px 16px;background:#121217;border:1px solid #2a2a33;
        border-radius:12px;min-width:110px}
  .card b{display:block;font-size:20px;color:#d6b872}
  .card span{font-size:11px;color:#8a8a93}
  #conn{font-size:12px;margin-top:8px}
</style></head><body>
<h1>CAR CONTROL</h1>
<div class="sub">Hold a button to drive. Release to stop. Keys: W A S D, X = stop</div>
<div class="pad">
  <button data-d="fl">Curve L</button><button data-d="f">Forward</button><button data-d="fr">Curve R</button>
  <button data-d="l">Left</button><button class="stop" id="stopBtn">STOP</button><button data-d="r">Right</button>
  <div></div><button data-d="b">Reverse</button><div></div>
</div>
<div class="row">Speed: <b id="spv">150</b>
  <input id="sp" type="range" min="60" max="255" value="150"></div>
<div>
  <div class="card"><b id="c1">0</b><span>Encoder 1</span></div>
  <div class="card"><b id="c2">0</b><span>Encoder 2</span></div>
  <div class="card"><b id="cm">stop</b><span>Command</span></div>
  <div class="card"><b id="cd">-</b><span>Distance (m)</span></div>
  <div class="card"><b id="cc">-</b><span>Calibrated</span></div>
  <div><button id="zeroBtn" style="height:44px;width:160px;margin:8px">Zero distance</button></div>
</div>
<div id="conn">connecting...</div>
<script>
let speed=150, cur=null, timer=null;
const sp=document.getElementById('sp'), spv=document.getElementById('spv');
sp.oninput=()=>{speed=+sp.value; spv.textContent=speed;};
function send(d){ fetch('/drive?d='+d+'&speed='+speed).catch(()=>{}); }
function hold(d){ if(cur===d) return; cur=d; send(d); clearInterval(timer); timer=setInterval(()=>send(d),200); }
function release(){ cur=null; clearInterval(timer); timer=null; send('s'); }
document.querySelectorAll('button[data-d]').forEach(b=>{
  const d=b.dataset.d;
  b.addEventListener('pointerdown',e=>{e.preventDefault(); b.classList.add('on'); hold(d);});
  ['pointerup','pointerleave','pointercancel'].forEach(ev=>b.addEventListener(ev,()=>{
    if(cur===d){ b.classList.remove('on'); release(); } else b.classList.remove('on'); }));
});
document.getElementById('stopBtn').addEventListener('pointerdown',()=>release());
const keys={w:'f',s:'b',a:'l',d:'r',q:'fl',e:'fr'};
addEventListener('keydown',e=>{ if(e.repeat) return; const k=e.key.toLowerCase();
  if(k==='x'||k===' ') release(); else if(keys[k]) hold(keys[k]); });
addEventListener('keyup',e=>{ const k=e.key.toLowerCase(); if(keys[k]&&cur===keys[k]) release(); });
document.getElementById('zeroBtn').addEventListener('click',()=>fetch('/zero').catch(()=>{}));
addEventListener('contextmenu',e=>e.preventDefault());
setInterval(()=>{
  fetch('/status').then(r=>r.json()).then(j=>{
    document.getElementById('c1').textContent=j.c1;
    document.getElementById('c2').textContent=j.c2;
    document.getElementById('cm').textContent=j.cmd;
    document.getElementById('cd').textContent=j.calibrated?j.distance_m.toFixed(2):'n/a';
    document.getElementById('cc').textContent=j.calibrated?'yes':'NO';
    document.getElementById('conn').textContent='connected'; document.getElementById('conn').style.color='#3ddc97';
  }).catch(()=>{ document.getElementById('conn').textContent='disconnected'; document.getElementById('conn').style.color='#ef6a6a'; });
},300);
</script></body></html>
)HTML";

void handleRoot() { server.send_P(200, "text/html", PAGE); }

void handleDrive() {
  String d = server.arg("d");
  int s = constrain(server.arg("speed").toInt(), 60, 255);
  curSpeed = s;
  if (d == "f")       { drive(s, s);       curCmd = "forward"; }
  else if (d == "b")  { drive(-s, -s);     curCmd = "reverse"; }
  else if (d == "l")  { drive(-s, s);      curCmd = "left"; }
  else if (d == "r")  { drive(s, -s);      curCmd = "right"; }
  else if (d == "fl") { drive(s / 3, s);   curCmd = "curve left"; }
  else if (d == "fr") { drive(s, s / 3);   curCmd = "curve right"; }
  else                { drive(0, 0);       curCmd = "stop"; }
  lastCmd = millis();
  server.send(200, "text/plain", "ok");
}

bool calibrated() { return COUNTS_PER_WHEEL_REV > 0 && WHEEL_DIAMETER_MM > 0; }

float distanceM() {   // metres travelled, from encoder 1 (0 until calibrated)
  if (!calibrated()) return 0;
  const float circ_m = 3.14159265f * WHEEL_DIAMETER_MM / 1000.0f;
  return DIST_SIGN * (float)counts1 / COUNTS_PER_WHEEL_REV * circ_m;
}
float speedMps = 0;   // updated in loop()

void handleStatus() {
  String j = "{\"t_ms\":" + String(millis()) +
             ",\"counts\":" + String(counts1) +
             ",\"distance_m\":" + String(distanceM(), 4) +
             ",\"speed_mps\":" + String(speedMps, 4) +
             ",\"calibrated\":" + String(calibrated() ? "true" : "false") +
             ",\"c1\":" + String(counts1) + ",\"c2\":" + String(counts2) +
             ",\"cmd\":\"" + curCmd + "\",\"speed\":" + String(curSpeed) + "}";
  server.send(200, "application/json", j);
}

void handleZero() {   // reset both counters (distance back to 0)
  counts1 = 0; counts2 = 0;
  server.send(200, "text/plain", "ok");
}

void setup() {
  Serial.begin(115200);
  int outs[] = {STBY, AIN1, AIN2, BIN1, BIN2};
  for (int p : outs) pinMode(p, OUTPUT);
  pwmSetup(PWMA, 0);
  pwmSetup(PWMB, 1);
  pinMode(ENC1_A, INPUT_PULLUP);
  pinMode(ENC1_B, INPUT_PULLUP);
  pinMode(ENC2_A, INPUT);
  pinMode(ENC2_B, INPUT);
  attachInterrupt(digitalPinToInterrupt(ENC1_A), onEncoder1, CHANGE);
  attachInterrupt(digitalPinToInterrupt(ENC2_A), onEncoder2, CHANGE);
  digitalWrite(STBY, HIGH);
  drive(0, 0);

  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  Serial.print("Connecting to "); Serial.print(WIFI_SSID);
  unsigned long t0 = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t0 < 15000) {
    delay(500); Serial.print(".");
  }
  Serial.println();
  if (WiFi.status() == WL_CONNECTED) {
    Serial.println("Connected to your Wi-Fi.");
    Serial.print("Open this address in your browser:  http://");
    Serial.println(WiFi.localIP());
    if (MDNS.begin("car")) Serial.println("Or try:  http://car.local");
  } else {
    Serial.println("Could not join your Wi-Fi (wrong name/password, or 5 GHz only). Starting own network.");
    WiFi.mode(WIFI_AP);
    WiFi.softAP(AP_SSID, AP_PASS);
    Serial.print("Join Wi-Fi \""); Serial.print(AP_SSID); Serial.print("\" (password "); Serial.print(AP_PASS); Serial.println(")");
    Serial.print("Open http://"); Serial.println(WiFi.softAPIP());
  }

  server.on("/", handleRoot);
  server.on("/drive", handleDrive);
  server.on("/status", handleStatus);
  server.on("/zero", handleZero);
  server.begin();
}

void loop() {
  server.handleClient();

  // speed estimate every 200 ms from the distance change (light smoothing)
  static unsigned long lastSpd = 0;
  static float lastDist = 0;
  if (millis() - lastSpd >= 200) {
    float d = distanceM();
    float inst = (d - lastDist) / ((millis() - lastSpd) / 1000.0f);
    speedMps = 0.6f * speedMps + 0.4f * inst;
    lastDist = d; lastSpd = millis();
  }

  // watchdog: stop if the browser stops sending commands
  if (curCmd != "stop" && millis() - lastCmd > WATCHDOG_MS) {
    drive(0, 0);
    curCmd = "stop";
  }
}
