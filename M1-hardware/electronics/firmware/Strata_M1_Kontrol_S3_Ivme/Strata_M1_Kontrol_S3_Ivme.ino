/* =====================================================================
   STRATA — Modül 1 — ESP #1 KONTROL KARTI — ESP32-S3 SÜRÜMÜ (v3, İVME)
   ---------------------------------------------------------------------
   Görev: taban sallanırken üst tablayı ters yöne götürüp
          binayı (tablayı) dünyaya göre sabit tutmak.

   x_b : tabanın masaya göre konumu   (taban encoder'ı, YT06)      [mm]
   x_r : tablanın tabana göre konumu  (530 motorun encoder'ı)     [mm]
   x_s : tablanın dünyaya göre konumu = x_b + x_r                  [mm]
   ON modunda hedef: x_r = -x_b  (±35 mm ile kırpılır)  →  x_s ≈ 0
   IVME modunda: üst katın İVMESİ ölçülür (MPU6050), ondan üst katın hızı
     bulunur ve tabla bu hızı sıfırlayacak yönde sürülür ("skyhook").
     Motor encoder'ı tablayı ortada tutar (yavaş merkezleme, kc).

   PINLER (ESP32-S3-N16R8; anten yukarıda, USB-C'ler aşağıda; hepsi SOL sırada)
     sol sıra yukarıdan: 3V3,3V3,RST,4,5,6,7,15,16,17,18,8,3,46,9,10,11,12,13,14,5Vin,GND
     BTS7960 #1 : RPWM 4, LPWM 5, R_EN+L_EN 6
     12 V algı  : 7   (bölücünün M noktası)
     Motor enc. : 15 (C1 yeşil), 16 (C2 sarı)
     Taban enc. : 17 (A beyaz), 18 (B yeşil)
     Limit      : 8, 9 (INPUT_PULLUP; NO→pin, COM→GND)
     LED        : 11 yeşil, 12 sarı, 13 kırmızı
     MPU6050 x2 : SDA 10 (yukarıdan 16.), SCL 14 (yukarıdan 20.), VCC 3V3, GND
                  ÜST KAT  sensörü: AD0 boş  → adres 0x68
                  TABAN    sensörü: AD0→3V3  → adres 0x69
     Kullanma   : 0, 3, 19, 20, 35, 36, 37, 45, 46, 48
   Arduino: kart "ESP32S3 Dev Module", "COM" yazan USB-C'den yükle.

   SERİ (115200)  — komutlar için "yardim" yaz
   Gerekli kütüphane: ESP32Encoder (madhephaestus)
   ===================================================================== */
#include <Arduino.h>
#include <ESP32Encoder.h>
#include <Preferences.h>
#include "driver/gpio.h"
#include <Wire.h>
#include "esp_log.h"

// ------------------------------------------------------------ pinler
const int PIN_RPWM = 4, PIN_LPWM = 5, PIN_EN = 6;
const int PIN_ENC_M_A = 15, PIN_ENC_M_B = 16;
const int PIN_ENC_B_A = 17, PIN_ENC_B_B = 18;
const int PIN_LIM1 = 8, PIN_LIM2 = 9;
const int PIN_VSENSE = 7;
const int PIN_LED_G = 11, PIN_LED_Y = 12, PIN_LED_R = 13;
const int PIN_SDA = 10, PIN_SCL = 14;
const uint8_t MPU_UST = 0x68, MPU_TABAN = 0x69;

// ------------------------------------------------------------ sabitler
const float CNT_PER_MM_M = 836.0f / 40.0f;   // 11 PPR × 4 × 19 / (GT2 20T = 40 mm/tur)
const float CNT_PER_MM_B = 2400.0f / 40.0f;  // 600 PPR × 4 / 40 mm
const float DT = 0.001f;                     // 1 kHz
const float REF_LIMIT = 35.0f;               // hedef kırpma [mm]
const float SOFT_LIMIT = 38.0f;              // bu aşılırsa FAULT [mm]
const float FOLLOW_ERR = 15.0f;              // takip hatası sınırı [mm]
const float V12_LOW = 11.0f, V12_OK = 11.5f; // acil stop eşikleri [V]

// ------------------------------------------------------------ ayarlar (NVS'e kaydedilir)
struct Ayar {
  float kp = 0.05f;     // [1/mm]
  float ki = 0.20f;     // [1/(mm·s)]
  float kd = 0.0015f;   // [s/mm]
  float kff = 0.0028f;  // [s/mm]  ≈ 1 / (530 RPM × 40 mm / 60)
  float dead = 0.06f;   // ölü bölge telafisi (0..1)
  float umax = 0.60f;   // PWM tavanı (0..1)
  int8_t dirMotor = 1, dirEncM = 1, dirEncB = 1;
  int8_t limSwap = 0;   // 1 ise LIM1 = + taraf
  int8_t hpf = 0;       // 1 ise taban ofseti yavaşça yok sayılır
  // --- ivme modu (sona eklendi; eski kayıtlarla uyumlu)
  float kv = 1.5f;      // hız geri beslemesi kazancı (boyutsuz)
  float kc = 0.6f;      // merkezleme [1/s]
  float iFc = 0.3f;     // ivme→hız süzgeç köşe frekansı [Hz]
  int8_t iEksen = 0;    // 0 = sensör X, 1 = sensör Y
  int8_t iYon = 1;      // +1 / -1
  float bias[2][2] = {{0, 0}, {0, 0}};  // [sensör][eksen] m/s²
} A;

Preferences prefs;
ESP32Encoder encM, encB;

// ------------------------------------------------------------ durum
enum Mod : uint8_t { M_OFF, M_LOCK, M_ON, M_JOG, M_HOME, M_FAULT, M_ESTOP, M_SIN, M_IVME };
const char *MOD_AD[] = {"OFF", "LOCK", "ON", "JOG", "HOME", "FAULT", "ESTOP", "SIN", "IVME"};

volatile Mod mod = M_OFF;
volatile const char *faultMsg = nullptr;
volatile float xb = 0, xr = 0, xs = 0, ref = 0, uOut = 0, v12 = 12.0f, fBase = 0;
volatile float jogTarget = 0;
volatile float sinAmp = 10, sinFreq = 0.5, sinOff = 0; volatile uint32_t sinT0 = 0;
volatile bool limitHit = false;
volatile uint32_t ctlBeat = 0;
volatile bool reqZero = false;
volatile uint32_t limitIgnoreUntil = 0;   // home sonrası switch'ten uzaklaşırken

// ivmeölçerler: ham değerler [sensör][eksen] m/s² (bias çıkarılmamış)
volatile float aHam[2][2] = {{0, 0}, {0, 0}};
volatile uint32_t aZaman[2] = {0, 0};   // son okuma (ms)
volatile bool mpuVar[2] = {false, false};
volatile float aUst = 0, aTaban = 0;    // kontrol ekseninde, bias'sız [m/s²]
volatile float rmsUst = 0, rmsTaban = 0;
volatile float vUst = 0;                // ivmeden bulunan üst kat hızı [mm/s]
// otomatik kalibrasyon
volatile int kalAsama = 0; volatile uint32_t kalT0 = 0; volatile bool kalBitti = false;
volatile float kalSonuc[2] = {0, 0}, kalOran = 0;
volatile bool taraIste = false;

// home
volatile int homeStage = 0;
volatile uint32_t homeT0 = 0;

// ------------------------------------------------------------ yardımcılar
static inline float clampf(float v, float lo, float hi) { return v < lo ? lo : (v > hi ? hi : v); }

void motorYaz(float u) {
  u = clampf(u, -A.umax, A.umax) * A.dirMotor;
  int pwm = (int)(fabsf(u) * 255.0f + 0.5f);
  if (u > 0) { analogWrite(PIN_LPWM, 0); analogWrite(PIN_RPWM, pwm); }
  else if (u < 0) { analogWrite(PIN_RPWM, 0); analogWrite(PIN_LPWM, pwm); }
  else { analogWrite(PIN_RPWM, 0); analogWrite(PIN_LPWM, 0); }
}

void motorKapat() {
  digitalWrite(PIN_EN, LOW);
  analogWrite(PIN_RPWM, 0);
  analogWrite(PIN_LPWM, 0);
  uOut = 0;
}

void fault(const char *msg) {
  motorKapat();
  faultMsg = msg;
  mod = M_FAULT;
}

bool limitBasili(int pin) { return digitalRead(pin) == LOW; }

void ayarYukle() {
  prefs.begin("strata", true);
  if (prefs.isKey("ayar")) prefs.getBytes("ayar", &A, sizeof(A));
  prefs.end();
}
void ayarKaydet() {
  prefs.begin("strata", false);
  prefs.putBytes("ayar", &A, sizeof(A));
  prefs.end();
}

// ------------------------------------------------------------ MPU6050
bool mpuYaz(uint8_t adr, uint8_t reg, uint8_t val) {
  Wire.beginTransmission(adr); Wire.write(reg); Wire.write(val);
  return Wire.endTransmission() == 0;
}
bool mpuBaslat(uint8_t adr) {
  if (!mpuYaz(adr, 0x6B, 0x00)) return false;  // uyandır
  delay(5);
  mpuYaz(adr, 0x1A, 0x03);   // DLPF ~44 Hz
  mpuYaz(adr, 0x19, 0x00);   // örnekleme 1 kHz
  mpuYaz(adr, 0x1C, 0x00);   // ±2 g
  return true;
}
bool mpuOku(uint8_t adr, float &ax, float &ay) {
  Wire.beginTransmission(adr); Wire.write(0x3B);
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom((int)adr, 4) != 4) return false;
  int16_t x = (Wire.read() << 8) | Wire.read();
  int16_t y = (Wire.read() << 8) | Wire.read();
  ax = x * (9.81f / 16384.0f); ay = y * (9.81f / 16384.0f);
  return true;
}
// 500 Hz okuma görevi (çekirdek 1) — I2C'yi sadece bu görev kullanır
void ivmeGorevi(void *) {
  const uint8_t adr[2] = {MPU_UST, MPU_TABAN};
  TickType_t last = xTaskGetTickCount();
  uint32_t n = 0;
  for (;;) {
    vTaskDelayUntil(&last, 2);
    n++;
    if (taraIste) {                                        // I2C tarama: hangi adreslerde cihaz var?
      taraIste = false;
      Serial.print("\nI2C tarama: ");
      int say = 0;
      for (uint8_t a = 1; a < 127; a++) {
        Wire.beginTransmission(a);
        if (Wire.endTransmission() == 0) { Serial.printf("0x%02X ", a); say++; }
      }
      Serial.printf(" -> %d cihaz bulundu\n(0x68 = ust kat, 0x69 = taban olmali)\n\n", say);
    }
    for (int i = 0; i < 2; i++) {
      if (!mpuVar[i]) { if (n % 500 == 0) mpuVar[i] = mpuBaslat(adr[i]); continue; }
      if (n % 500 == 250) mpuBaslat(adr[i]);   // sensör sökülüp takılırsa uyku modunda kalmasın
      float ax, ay;
      if (mpuOku(adr[i], ax, ay)) { aHam[i][0] = ax; aHam[i][1] = ay; aZaman[i] = millis(); }
      else if (millis() - aZaman[i] > 1000) mpuVar[i] = false;
    }
  }
}

// ------------------------------------------------------------ kontrol görevi (1 kHz, çekirdek 0)
void kontrolGorevi(void *) {
  float integ = 0, xrPrev = 0, xbPrev = 0, vbF = 0, vrF = 0, xbMean = 0;
  float v12F = 12.0f;
  uint32_t takipSayac = 0, n = 0, estopOkSayac = 0;
  // ivme
  float aYavas = 0, refI = 0; Mod oncekiMod = M_OFF;
  float kAcc[2][2] = {{0, 0}, {0, 0}}, kV[2] = {0, 0}, kAy[2] = {0, 0};
  double kSxy[2] = {0, 0}, kSxx[2] = {0, 0}, kSyy = 0; uint32_t kN = 0;
  // frekans ölçümü
  bool ustte = false; uint32_t sonGecis = 0; float periyot = 0;
  TickType_t last = xTaskGetTickCount();

  for (;;) {
    vTaskDelayUntil(&last, 1);
    n++;
    ctlBeat = n;

    if (reqZero) { encM.clearCount(); encB.clearCount(); xrPrev = xbPrev = xbMean = 0; integ = 0; reqZero = false; }

    // --- ölç
    float b = A.dirEncB * (float)encB.getCount() / CNT_PER_MM_B;
    float r_ = A.dirEncM * (float)encM.getCount() / CNT_PER_MM_M;
    float vb = (b - xbPrev) / DT, vr = (r_ - xrPrev) / DT;
    xbPrev = b; xrPrev = r_;
    vbF += 0.05f * (vb - vbF);       // ~20 ms süzgeç
    vrF += 0.10f * (vr - vrF);
    xbMean += (DT / 5.0f) * (b - xbMean);   // 5 s ortalama (hpf için)
    xb = b; xr = r_; xs = b + r_;

    // --- ivme (kontrol ekseni, bias'sız)
    {
      int e = A.iEksen;
      float au = A.iYon * (aHam[0][e] - A.bias[0][e]);
      float at = A.iYon * (aHam[1][e] - A.bias[1][e]);
      aUst = au; aTaban = at;
      aYavas += (DT / 3.0f) * (au - aYavas);               // eğim/ofset kayması
      float aHp = (au - aYavas) * 1000.0f;                 // mm/s²
      float wc = 2.0f * PI * A.iFc;
      vUst += (aHp - wc * vUst) * DT;                      // sızdıran integral → hız
      rmsUst = sqrtf(rmsUst * rmsUst + (DT / 1.0f) * (au * au - rmsUst * rmsUst));
      rmsTaban = sqrtf(rmsTaban * rmsTaban + (DT / 1.0f) * (at * at - rmsTaban * rmsTaban));
    }

    // --- otomatik ivme kalibrasyonu
    if (kalAsama == 1) {                                   // 0,5 s hareketsiz: bias
      if (millis() - kalT0 < 5) { kAcc[0][0] = kAcc[0][1] = kAcc[1][0] = kAcc[1][1] = 0; kN = 0; }
      for (int i = 0; i < 2; i++) for (int k = 0; k < 2; k++) kAcc[i][k] += aHam[i][k];
      kN++;
      if (millis() - kalT0 > 500) {
        for (int i = 0; i < 2; i++) for (int k = 0; k < 2; k++) A.bias[i][k] = kAcc[i][k] / kN;
        kV[0] = kV[1] = kAy[0] = kAy[1] = 0; kSxy[0] = kSxy[1] = kSxx[0] = kSxx[1] = kSyy = 0;
        sinAmp = 10; sinFreq = 1.0f; sinOff = 0; sinT0 = millis(); mod = M_SIN;
        kalAsama = 2; kalT0 = millis();
      }
    } else if (kalAsama == 2) {                            // 3 s sin: hangi eksen, hangi yön
      if (mod != M_SIN) { kalAsama = 0; }
      else {
        float wc = 2.0f * PI * 0.3f;
        float vEnc = vbF + vrF;                            // encoder'dan üst kat hızı [mm/s]
        for (int k = 0; k < 2; k++) {
          float a = (aHam[0][k] - A.bias[0][k]);
          kAy[k] += (DT / 3.0f) * (a - kAy[k]);
          kV[k] += ((a - kAy[k]) * 1000.0f - wc * kV[k]) * DT;
          if (millis() - kalT0 > 1000) { kSxy[k] += kV[k] * vEnc; kSxx[k] += kV[k] * kV[k]; }
        }
        if (millis() - kalT0 > 1000) kSyy += vEnc * vEnc;
        if (millis() - kalT0 > 4000) {
          motorKapat(); mod = M_OFF;
          for (int k = 0; k < 2; k++) kalSonuc[k] = (kSxx[k] > 0 && kSyy > 0) ? kSxy[k] / sqrt(kSxx[k] * kSyy) : 0;
          int best = fabsf(kalSonuc[1]) > fabsf(kalSonuc[0]) ? 1 : 0;
          A.iEksen = best; A.iYon = kalSonuc[best] >= 0 ? 1 : -1;
          kalOran = (kSyy > 0) ? sqrt(kSxx[best] / kSyy) : 0;
          kalAsama = 0; kalBitti = true;
        }
      }
    }

    // --- tabanın sallanma frekansı (ortalama etrafında yukarı geçişler)
    float d = b - xbMean;
    uint32_t now = millis();
    if (!ustte && d > 1.0f) {
      ustte = true;
      if (sonGecis) periyot = (now - sonGecis) / 1000.0f;
      sonGecis = now;
    } else if (ustte && d < -1.0f) ustte = false;
    fBase = (sonGecis && now - sonGecis < 3000 && periyot > 0.05f) ? 1.0f / periyot : 0.0f;

    // --- 12 V (100 Hz)
    if (n % 10 == 0) {
      v12F += 0.3f * (analogReadMilliVolts(PIN_VSENSE) * 4.0f / 1000.0f - v12F);
      v12 = v12F;
      if (v12F < V12_LOW && mod != M_ESTOP) { motorKapat(); mod = M_ESTOP; estopOkSayac = 0; }
      if (mod == M_ESTOP) {
        estopOkSayac = (v12F > V12_OK) ? estopOkSayac + 1 : 0;
        if (estopOkSayac > 50) mod = M_OFF;      // 0,5 s boyunca 12 V → OFF (kendiliğinden çalışmaz)
      }
    }

    // --- limitler
    bool l1 = limitBasili(PIN_LIM1), l2 = limitBasili(PIN_LIM2);
    limitHit = l1 || l2;

    Mod m = mod;
    bool yeniGiris = (m != oncekiMod); oncekiMod = m;
    if (m == M_OFF || m == M_FAULT || m == M_ESTOP) { integ = 0; takipSayac = 0; continue; }

    // --- HOME: yavaşça - yöne git, switch'e değince konumu ata, sonra 0'a JOG
    if (m == M_HOME) {
      if (millis() - homeT0 > 10000) { fault("home zaman asimi"); continue; }
      if (l1 || l2) {
        bool plus = (l1 && A.limSwap) || (l2 && !A.limSwap);
        float pos = plus ? 40.0f : -40.0f;
        encM.setCount((int64_t)(A.dirEncM * pos * CNT_PER_MM_M));
        xrPrev = pos; integ = 0;
        jogTarget = 0; limitIgnoreUntil = millis() + 3000; mod = M_JOG;
        continue;
      }
      digitalWrite(PIN_EN, HIGH);
      motorYaz(-0.18f);
      uOut = -0.18f;
      continue;
    }

    if (limitHit && millis() > limitIgnoreUntil) { fault("limit switch"); continue; }
    if (fabsf(r_) > SOFT_LIMIT) { fault("yazilim siniri"); continue; }

    // --- hedef
    float rdot = 0;
    if (m == M_ON) {
      float base = A.hpf ? (b - xbMean) : b;
      ref = clampf(-base, -REF_LIMIT, REF_LIMIT);
      rdot = (fabsf(ref) < REF_LIMIT) ? -vbF : 0.0f;
    } else if (m == M_SIN) {
      float w = 2.0f * PI * sinFreq, t = (millis() - sinT0) / 1000.0f;
      ref = clampf(sinOff + sinAmp * sinf(w * t), -REF_LIMIT, REF_LIMIT);
      rdot = sinAmp * w * cosf(w * t);
    } else if (m == M_IVME) {
      if (!mpuVar[0] || millis() - aZaman[0] > 50) { fault("ust kat ivmeolceri okunmuyor"); continue; }
      if (yeniGiris) refI = r_;
      rdot = -A.kv * vUst - A.kc * refI;                   // üst kat hızını sıfırla + yavaşça ortala
      refI += rdot * DT;
      if (refI > REF_LIMIT) { refI = REF_LIMIT; if (rdot > 0) rdot = 0; }
      if (refI < -REF_LIMIT) { refI = -REF_LIMIT; if (rdot < 0) rdot = 0; }
      ref = refI;
    } else if (m == M_LOCK) ref = 0;
    else ref = clampf(jogTarget, -REF_LIMIT, REF_LIMIT);

    // --- PID + ileri besleme
    float e = ref - r_;
    float u = A.kp * e + A.ki * integ - A.kd * vrF + A.kff * rdot;
    bool doymus = fabsf(u) >= A.umax;
    if (!(doymus && (u * e > 0))) integ += e * DT;                 // anti-windup
    if (A.ki > 0) integ = clampf(integ, -0.3f / A.ki, 0.3f / A.ki);
    if (fabsf(e) > 0.2f && fabsf(u) > 0.002f) u += (u > 0 ? A.dead : -A.dead);
    u = clampf(u, -A.umax, A.umax);

    takipSayac = (fabsf(e) > FOLLOW_ERR) ? takipSayac + 1 : 0;
    if (takipSayac > 300) { fault("takip hatasi (yon ayarlarini kontrol et)"); continue; }

    digitalWrite(PIN_EN, HIGH);
    motorYaz(u);
    uOut = u;
  }
}

// ------------------------------------------------------------ seri
enum Cikis { OUT_JSON, OUT_PLOT, OUT_OFF } cikis = OUT_JSON;

void durumYaz() {
  Serial.printf("\n--- DURUM ---\nmod: %s%s%s\n", MOD_AD[mod],
                faultMsg && mod == M_FAULT ? "  sebep: " : "", faultMsg && mod == M_FAULT ? (const char *)faultMsg : "");
  Serial.printf("x_b %.2f  x_r %.2f  x_s %.2f mm   u %.2f   12V %.1f   f_taban %.2f Hz   limit %s\n",
                xb, xr, xs, uOut, v12, fBase, limitHit ? "BASILI" : "-");
  Serial.printf("kp %.4f ki %.3f kd %.4f kff %.4f dead %.3f max %.2f\n", A.kp, A.ki, A.kd, A.kff, A.dead, A.umax);
  Serial.printf("mdir %d mencdir %d bencdir %d limswap %d hpf %d\n", A.dirMotor, A.dirEncM, A.dirEncB, A.limSwap, A.hpf);
  Serial.printf("IVME: ust %s  taban %s   eksen %c yon %d   kv %.2f kc %.2f ifc %.2f\n",
                mpuVar[0] ? "VAR" : "YOK", mpuVar[1] ? "VAR" : "YOK", A.iEksen ? 'Y' : 'X', A.iYon, A.kv, A.kc, A.iFc);
  Serial.printf("      a_ust %.2f  a_taban %.2f m/s2   RMS: ust %.2f  taban %.2f", aUst, aTaban, rmsUst, rmsTaban);
  if (rmsTaban > 0.05f) Serial.printf("   (ust/taban = %%%d)", (int)(100.0f * rmsUst / rmsTaban));
  Serial.println("\n");
}

void yardim() {
  Serial.println(
    "\nKOMUTLAR\n"
    "  on            izolasyon AÇIK (tabla tabanın tersine gider)\n"
    "  lock          tabla tabana kilitli (bina tabanla sallanır = 'sistem kapalı' demosu)\n"
    "  off           motor serbest\n"
    "  jog 10        tablayı tabana göre +10 mm'ye götür ve tut\n"
    "  sin 10 0.5    tabla ±10 mm, 0.5 Hz durmadan gidip gelir (dur: off)\n"
    "  tek 20 0.5    tabla 0 ile +20 mm arasinda gidip gelir (tek taraf; -20 = ters taraf)\n"
    "  zero          iki encoder'ı da sıfırla (tabla ve taban ortadayken)\n"
    "  home          limit switch ile sıfır bul (switch'ler takılıysa)\n"
    "  reset         FAULT'u temizle → OFF\n"
    "  kp/ki/kd/kff/dead/max <sayı>   ayar değiştir\n"
    "  mdir | mencdir | bencdir | limswap   yön çevir\n"
    "  hpf on|off    taban ofsetini yok say\n"
    "  ivme          IVME modu: ust katin ivmesine gore kontrol (MPU6050)\n"
    "  ikal          ivmeolcer kalibrasyonu (tabla+taban ortada, sallayici KAPALI; tabla 4 s sallanir)\n"
    "  kv/kc/ifc <sayı>   ivme modu ayarlari (hiz kazanci / ortalama / suzgec Hz)\n"
    "  ieksen | iyon  ivme eksenini / yonunu elle degistir\n"
    "  out json|plot|off   seri çıkış biçimi (plot = Serial Plotter)\n"
    "  kaydet        ayarları kalıcı kaydet\n"
    "  durum         durumu yaz\n");
}

void komut(String s) {
  s.trim(); s.toLowerCase();
  if (!s.length()) return;
  int sp = s.indexOf(' ');
  String c = sp < 0 ? s : s.substring(0, sp);
  String a = sp < 0 ? "" : s.substring(sp + 1);
  float v = a.toFloat();
  bool hazir = (mod != M_FAULT && mod != M_ESTOP);

  if (c == "on")        { if (hazir) mod = M_ON; else Serial.println("once 'reset' (veya 12V yok)"); }
  else if (c == "ivme") {
    if (!hazir) Serial.println("once 'reset' (veya 12V yok)");
    else if (!mpuVar[0]) Serial.println("ust kat ivmeolceri bulunamadi (kablolar? adres 0x68?)");
    else mod = M_IVME;
  }
  else if (c == "ikal") {
    if (!hazir) Serial.println("once 'reset' (veya 12V yok)");
    else if (!mpuVar[0]) Serial.println("ust kat ivmeolceri bulunamadi");
    else { motorKapat(); mod = M_LOCK; kalAsama = 1; kalT0 = millis(); Serial.println("kalibrasyon: 0,5 s bekle, sonra tabla 3 s sallanacak..."); return; }
  }
  else if (c == "kv")   A.kv = clampf(v, 0, 10);
  else if (c == "kc")   A.kc = clampf(v, 0, 5);
  else if (c == "ifc")  A.iFc = clampf(v, 0.05f, 2.0f);
  else if (c == "tara")   { taraIste = true; return; }
  else if (c == "ieksen") A.iEksen = !A.iEksen;
  else if (c == "iyon")   A.iYon = -A.iYon;
  else if (c == "lock") { if (hazir) mod = M_LOCK; else Serial.println("once 'reset' (veya 12V yok)"); }
  else if (c == "off")  { motorKapat(); if (mod != M_ESTOP) mod = M_OFF; }
  else if (c == "jog")  { if (hazir) { jogTarget = v; mod = M_JOG; } }
  else if (c == "tek")  { if (hazir) { int sp2 = a.indexOf(' '); float d = clampf(a.toFloat(), -30, 30); sinAmp = d / 2; sinOff = d / 2; sinFreq = sp2 > 0 ? clampf(a.substring(sp2 + 1).toFloat(), 0.1f, 3.0f) : 0.5f; sinT0 = millis() - (uint32_t)(750.0f / sinFreq); mod = M_SIN; } }
  else if (c == "sin")  { if (hazir) { int sp2 = a.indexOf(' '); sinAmp = clampf(a.toFloat(), 0, 30); sinFreq = sp2 > 0 ? clampf(a.substring(sp2 + 1).toFloat(), 0.1f, 3.0f) : 0.5f; sinOff = 0; sinT0 = millis(); mod = M_SIN; } }
  else if (c == "zero") { motorKapat(); mod = (mod == M_ESTOP) ? M_ESTOP : M_OFF; reqZero = true; Serial.println("sifirlandi"); }
  else if (c == "home") { if (hazir) { homeT0 = millis(); mod = M_HOME; } }
  else if (c == "reset"){ if (mod == M_FAULT) { faultMsg = nullptr; mod = M_OFF; } }
  else if (c == "kp")   A.kp = v;
  else if (c == "ki")   A.ki = v;
  else if (c == "kd")   A.kd = v;
  else if (c == "kff")  A.kff = v;
  else if (c == "dead") A.dead = clampf(v, 0, 0.3f);
  else if (c == "max")  A.umax = clampf(v, 0.05f, 1.0f);
  else if (c == "mdir")    { motorKapat(); mod = (mod == M_ESTOP) ? M_ESTOP : M_OFF; A.dirMotor = -A.dirMotor; }
  else if (c == "mencdir") { motorKapat(); mod = (mod == M_ESTOP) ? M_ESTOP : M_OFF; A.dirEncM = -A.dirEncM; reqZero = true; }
  else if (c == "bencdir") { motorKapat(); mod = (mod == M_ESTOP) ? M_ESTOP : M_OFF; A.dirEncB = -A.dirEncB; reqZero = true; }
  else if (c == "limswap") A.limSwap = !A.limSwap;
  else if (c == "hpf")  A.hpf = (a == "on");
  else if (c == "out")  cikis = (a == "plot") ? OUT_PLOT : (a == "off" ? OUT_OFF : OUT_JSON);
  else if (c == "kaydet") { ayarKaydet(); Serial.println("kaydedildi"); }
  else if (c == "durum")  { durumYaz(); return; }
  else if (c == "yardim" || c == "help") { yardim(); return; }
  else { Serial.println("bilinmeyen komut — 'yardim' yaz"); return; }
  durumYaz();
}

// ------------------------------------------------------------ setup / loop
void setup() {
  pinMode(PIN_EN, OUTPUT); digitalWrite(PIN_EN, LOW);
  pinMode(PIN_RPWM, OUTPUT); pinMode(PIN_LPWM, OUTPUT);
  analogWrite(PIN_RPWM, 0); analogWrite(PIN_LPWM, 0);
  pinMode(PIN_LED_G, OUTPUT); pinMode(PIN_LED_Y, OUTPUT); pinMode(PIN_LED_R, OUTPUT);
  pinMode(PIN_LIM1, INPUT_PULLUP); pinMode(PIN_LIM2, INPUT_PULLUP);
  analogSetPinAttenuation(PIN_VSENSE, ADC_11db);

  Serial.setTxBufferSize(2048);
  Serial.begin(115200);
  ayarYukle();

  encM.attachFullQuad(PIN_ENC_M_A, PIN_ENC_M_B);
  encB.attachFullQuad(PIN_ENC_B_A, PIN_ENC_B_B);
  encM.setFilter(250); encB.setFilter(250);
  const gpio_num_t pu[] = {GPIO_NUM_17, GPIO_NUM_18, GPIO_NUM_15, GPIO_NUM_16};
  for (auto g : pu) { gpio_pulldown_dis(g); gpio_pullup_en(g); }
  encM.clearCount(); encB.clearCount();

  delay(300);
  Serial.println("\nSTRATA M1 kontrol v3 (ivme) — 'yardim' yaz. Acilista tabla ve taban ORTADA olmali (yoksa 'zero').");
  esp_log_level_set("i2c.master", ESP_LOG_NONE);   // sensör yokken ekranı doldurmasın
  esp_log_level_set("i2c", ESP_LOG_NONE);
  Wire.begin(PIN_SDA, PIN_SCL, 400000);
  Wire.setTimeOut(5);
  mpuVar[0] = mpuBaslat(MPU_UST);
  mpuVar[1] = mpuBaslat(MPU_TABAN);
  Serial.printf("MPU6050: ust kat %s, taban %s\n", mpuVar[0] ? "VAR" : "YOK", mpuVar[1] ? "VAR" : "YOK");
  xTaskCreatePinnedToCore(ivmeGorevi, "ivme", 4096, nullptr, 3, nullptr, 1);
  xTaskCreatePinnedToCore(kontrolGorevi, "kontrol", 4096, nullptr, 5, nullptr, 0);
}

void loop() {
  static String satir;
  static uint32_t tJson = 0, tLed = 0, sonBeat = 0, tBeat = 0;
  uint32_t now = millis();

  // komutlar
  while (Serial.available()) {
    char ch = Serial.read();
    if (ch == '\n' || ch == '\r') { if (satir.length()) komut(satir); satir = ""; }
    else if (satir.length() < 60) satir += ch;
  }

  // kontrol görevi yaşıyor mu? (50 ms)
  if (ctlBeat != sonBeat) { sonBeat = ctlBeat; tBeat = now; }
  else if (tBeat && now - tBeat > 300 && (mod == M_ON || mod == M_LOCK || mod == M_JOG || mod == M_SIN || mod == M_HOME || mod == M_IVME)) fault("kontrol dongusu durdu");
  if (!tBeat) tBeat = now;

  if (kalBitti) {
    kalBitti = false;
    Serial.printf("\nKALIBRASYON BITTI: X uyumu %.2f, Y uyumu %.2f  ->  eksen %c, yon %d  (olcek %.2f)\n",
                  kalSonuc[0], kalSonuc[1], A.iEksen ? 'Y' : 'X', A.iYon, kalOran);
    if (fabsf(kalSonuc[A.iEksen]) < 0.7f) Serial.println("UYARI: uyum dusuk (<0.7). Sensor saglam yapismis mi? Tabla gercekten sallandi mi?");
    else Serial.println("Iyi. 'kaydet' yaz, sonra sallayiciyi baslatip 'ivme' dene.");
  }

  // 100 Hz çıkış
  if (now - tJson >= 10) {
    tJson = now;
    char buf[260];
    int n = 0;
    if (cikis == OUT_JSON) {
      const char *f = (mod == M_FAULT && faultMsg) ? (const char *)faultMsg : nullptr;
      n = snprintf(buf, sizeof(buf),
                   "{\"t_ms\":%lu,\"src\":\"m1\",\"x_b_mm\":%.2f,\"x_s_mm\":%.2f,\"u\":%.2f,\"mode\":\"%s\",\"limit\":%s,\"a_s_ms2\":%.2f,\"a_b_ms2\":%.2f,\"fault\":%s%s%s}\n",
                   (unsigned long)now, xb, xs, uOut, MOD_AD[mod], limitHit ? "true" : "false", aUst, aTaban,
                   f ? "\"" : "", f ? f : "null", f ? "\"" : "");
    } else if (cikis == OUT_PLOT) {
      n = snprintf(buf, sizeof(buf), "taban:%.2f,tabla_dunya:%.2f,tabla_tabana_gore:%.2f,hedef:%.2f,ivme_ust:%.2f,ivme_taban:%.2f\n", xb, xs, xr, ref, aUst, aTaban);
    }
    if (n > 0 && Serial.availableForWrite() >= n) Serial.write((const uint8_t *)buf, n);
  }

  // LED'ler
  if (now - tLed >= 100) {
    tLed = now;
    bool blink = (now / 250) % 2;
    Mod m = mod;
    digitalWrite(PIN_LED_G, m == M_ON || (m == M_IVME && blink));
    digitalWrite(PIN_LED_Y, m == M_OFF || m == M_LOCK || m == M_JOG || m == M_SIN || (m == M_HOME && blink));
    digitalWrite(PIN_LED_R, m == M_FAULT || (m == M_ESTOP && blink));
  }
}
