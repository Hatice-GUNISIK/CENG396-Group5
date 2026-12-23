/* =====================================================================
   STRATA — Modül 1 — ESP #2 SALLAYICI KARTI — ESP32-S3 SÜRÜMÜ (v2 krank)
   ---------------------------------------------------------------------
   319 RPM encoder'sız motor + krank diski + biyel → kızak → yaylar → taban.
   Motor tek yöne döner; hız = sallama frekansı (≈ RPM / 60 Hz).
   Genlik krank diskindeki delikle seçilir (5 / 10 / 15 mm).

   PINLER (ESP32-S3-N16R8 kartı; anten yukarıda, USB'ler aşağıda, hepsi SOL sırada)
     BTS7960 #2 : RPWM 4, LPWM 5, R_EN+L_EN 6
     Pot        : 7  (orta bacak)
     Buton      : 17 → GND
     Taban limit: 18, 8  (INPUT_PULLUP; NO→pin, COM→GND)
     12 V algı  : 9  ← bölücünün ORTA (M) noktası
     Kullanma   : 0, 3, 19, 20, 35, 36, 37, 45, 46, 48
   Arduino: kart "ESP32S3 Dev Module", "COM" yazan USB-C'den yükle.

   SERİ (115200): "yardim"
   ===================================================================== */
#include <Arduino.h>

const int PIN_RPWM = 4, PIN_LPWM = 5, PIN_EN = 6;
const int PIN_POT = 7, PIN_BTN = 17;
const int PIN_LIM1 = 18, PIN_LIM2 = 8;
const int PIN_VSENSE = 9;
const bool VSENSE_BAGLI = true;

float uMin = 0.25f;      // potun en düşük ucundaki PWM (motor ancak dönmeye başlar)
float uMax = 0.60f;      // potun en yüksek ucundaki PWM
float rampa = 0.40f;     // yumuşak kalkış: saniyede PWM artışı
int8_t yon = 1;
const float RPM_TAM = 319.0f;   // %100 PWM'de yüksüz hız

bool calisiyor = false;
bool hata = false;
const char *hataMsg = "";
float uCmd = 0, potF = 0, v12 = 12.0f;

void motorYaz(float u) {
  int pwm = (int)(constrain(u, 0.0f, 1.0f) * 255.0f + 0.5f);
  if (pwm == 0) { analogWrite(PIN_RPWM, 0); analogWrite(PIN_LPWM, 0); digitalWrite(PIN_EN, LOW); return; }
  digitalWrite(PIN_EN, HIGH);
  if (yon > 0) { analogWrite(PIN_LPWM, 0); analogWrite(PIN_RPWM, pwm); }
  else         { analogWrite(PIN_RPWM, 0); analogWrite(PIN_LPWM, pwm); }
}

void durdur(const char *sebep, bool hataMi) {
  calisiyor = false;
  uCmd = 0;
  motorYaz(0);
  if (hataMi) { hata = true; hataMsg = sebep; }
  Serial.printf(">> DURDU: %s\n", sebep);
}

void yardim() {
  Serial.println(
    "\nKOMUTLAR\n"
    "  basla / dur     butonla aynı\n"
    "  min <0..1>      potun alt ucundaki PWM (varsayılan 0.25)\n"
    "  max <0..1>      potun üst ucundaki PWM (varsayılan 0.60)\n"
    "  yon             dönüş yönünü çevir\n"
    "  durum           durumu yaz\n"
    "Butona bas: başlat/durdur. Hata varsa ilk basış hatayı temizler.\n");
}

void komut(String s) {
  s.trim(); s.toLowerCase();
  int sp = s.indexOf(' ');
  String c = sp < 0 ? s : s.substring(0, sp);
  float v = sp < 0 ? 0 : s.substring(sp + 1).toFloat();
  if (c == "basla") { if (!hata) calisiyor = true; }
  else if (c == "dur") durdur("komut", false);
  else if (c == "min") uMin = constrain(v, 0.0f, 1.0f);
  else if (c == "max") uMax = constrain(v, 0.0f, 1.0f);
  else if (c == "yon") { durdur("yon degisti", false); yon = -yon; }
  else if (c == "yardim" || c == "help") { yardim(); return; }
  else if (c != "durum") { Serial.println("bilinmeyen komut — 'yardim'"); return; }
  Serial.printf("min %.2f  max %.2f  yon %d\n", uMin, uMax, yon);
}

void setup() {
  pinMode(PIN_EN, OUTPUT); digitalWrite(PIN_EN, LOW);
  pinMode(PIN_RPWM, OUTPUT); pinMode(PIN_LPWM, OUTPUT);
  analogWrite(PIN_RPWM, 0); analogWrite(PIN_LPWM, 0);
  pinMode(PIN_BTN, INPUT_PULLUP);
  pinMode(PIN_LIM1, INPUT_PULLUP); pinMode(PIN_LIM2, INPUT_PULLUP);
  analogSetPinAttenuation(PIN_POT, ADC_11db);
  analogSetPinAttenuation(PIN_VSENSE, ADC_11db);
  Serial.begin(115200);
  delay(300);
  potF = analogRead(PIN_POT) / 4095.0f;
  Serial.println("\nSTRATA M1 sallayici v2 (krank) — butona bas: basla/dur. 'yardim' yaz.");
}

void loop() {
  static uint32_t tLast = 0, tPrint = 0, tBtn = 0;
  static bool btnOnceki = false, btnKararli = false;
  static String satir;
  uint32_t now = millis();
  if (now - tLast < 5) return;            // 200 Hz
  float dt = (now - tLast) / 1000.0f;
  tLast = now;

  while (Serial.available()) {
    char ch = Serial.read();
    if (ch == '\n' || ch == '\r') { if (satir.length()) komut(satir); satir = ""; }
    else if (satir.length() < 40) satir += ch;
  }

  // --- buton (20 ms debounce)
  bool b = digitalRead(PIN_BTN) == LOW;
  if (b != btnOnceki) { tBtn = now; btnOnceki = b; }
  if (now - tBtn > 20 && b != btnKararli) {
    btnKararli = b;
    if (b) {                                   // basıldı
      if (hata) { hata = false; Serial.println(">> hata temizlendi"); }
      else if (calisiyor) durdur("buton", false);
      else { calisiyor = true; Serial.println(">> BASLADI"); }
    }
  }

  // --- 12 V (acil stop) — bırakılınca motor KENDİLİĞİNDEN başlamasın
  if (VSENSE_BAGLI) {
    v12 += 0.2f * (analogReadMilliVolts(PIN_VSENSE) * 4.0f / 1000.0f - v12);
    if (v12 < 11.0f && calisiyor) durdur("12V yok (acil stop / rocker)", false);
  }

  // --- limitler
  if (calisiyor && (digitalRead(PIN_LIM1) == LOW || digitalRead(PIN_LIM2) == LOW))
    durdur("taban limit switch", true);

  // --- pot → hedef PWM
  potF += 0.05f * (analogRead(PIN_POT) / 4095.0f - potF);
  float hedef = 0;
  if (calisiyor && potF > 0.03f) hedef = uMin + (uMax - uMin) * potF;

  // --- yumuşak kalkış / iniş
  if (!calisiyor) uCmd = 0;
  else if (uCmd < hedef) uCmd = min(hedef, max(uCmd, uMin * 0.8f) + rampa * dt);
  else uCmd = max(hedef, uCmd - 2.0f * rampa * dt);
  motorYaz(uCmd);

  // --- 5 Hz durum
  if (now - tPrint >= 200) {
    tPrint = now;
    float fTahmin = uCmd * RPM_TAM / 60.0f;
    Serial.printf("%s  pot %3d%%  pwm %.2f  ~f %.1f Hz (tahmini)  12V %.1f%s%s\n",
                  hata ? "HATA" : (calisiyor ? "CALISIYOR" : "DURDU"),
                  (int)(potF * 100), uCmd, fTahmin, v12,
                  hata ? "  sebep: " : "", hata ? hataMsg : "");
  }
}
