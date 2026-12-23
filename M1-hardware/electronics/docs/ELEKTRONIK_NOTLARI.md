# STRATA — Modül 1 Elektronik: Devir Notu (2 Aralık 2026, 12:20)

> Bu dosya, önceki Claude oturumunda yapılan her şeyi yeni bir oturuma aktarmak için yazıldı.
> **Yeni Claude'a:** Zeynep ile **Türkçe** konuş. **Adım adım ve basit** git, her mesajda **tek bir iş** ver.
> Fazla ayrıntı kafasını karıştırıyor. Fotoğraf veya ekran görüntüsü atınca ona göre yönlendir.
> Kabloları söylerken pinin **fiziksel yerini** de söyle ("sağ sıra yukarıdan 9."). Ekran görüntülerindeki fare imlecine yorum yapma.

---

## 1. Proje özeti

- **Ders:** GTÜ CENG 396, grup projesi "Strata" (aktif taban izolasyonu gösterimi). Zeynep'in alt ekibi **Modül 1**'den sorumlu: fiziksel stabilizasyon ve kontrol.
- **Demo:** **4 Aralık 2026 Cuma**, hocaya **canlı** gösterilecek (video değil). Her modül tek başına çalışmalı.
- **Fikir:** Taban (deprem) sallanır. Üst tabla, motorla tabanın **tersine** gider, böylece üstündeki bina dünyaya göre sabit kalır.
  - `x_b` = tabanın masaya göre konumu (taban encoder'ı)
  - `x_r` = tablanın tabana göre konumu (tabla motorunun encoder'ı)
  - `x_s = x_b + x_r` (tablanın dünyaya göre konumu)
  - Hedef: `x_r = −x_b`
- **Sallayıcı (son karar, arkadaşın önerisi):** **krank mekanizması.** Motor miline 3D baskı disk takılıyor, diskte 5 / 10 / 15 mm pim delikleri var (genliği bu seçiyor). Biyel kolu → kızak (M5 mil üstünde) → yaylar → taban. Motor tek yöne döner, hız = frekans.
  - Sallayıcı kayışı ve idler'ı **kaldırıldı**.
  - Motor: **JGB37-520 12 V 319 RPM, encoder'sız** (Robotistan). **Henüz gelmedi.**
- **Ekip planı (arkadaşın 30 Kasım belgesi) esas.** Güç zinciri, pinler ve yazılım bu plana göre yapıldı. Tek fark: ESP #2 artık 30 pinli bir kart (pin numaraları aynı).

---

## 2. Güç hattı (şu anki gerçek hâli)

```
12 V 5 A adaptör → DC jak (+) → sigorta (3 A cam, GEÇİCİ, bantlı) → ROCKER → [A noktası] → ACİL STOP (NC) → BTS#1 B+ ve BTS#2 B+
                                                                  │
                                                                  └→ HW-412 kırmızı kart IN+  (12 V → 5 V USB)
DC jak (−) = GND
```

- **Rocker:** KCD1, yuvarlak, ışıklı, **3 bacak**.
  - **Orta bacak** = sigortadan gelen kırmızı.
  - **Sağ bacak** = A noktası (acil stop'a ve kırmızı karta gider).
  - **Sol bacak** = ışık içindir, **boş**.
  - **AÇIK** = orta–sağ bip veren konum. **KAPALI** = noktalı taraf basılı.
- **Acil stop:** 4 bacak = 2 ayrı NC çift. **Bir çift** kullanılıyor: bir bacakta rocker sağdan gelen kablo, diğer bacakta iki BTS'nin B+ kablosu (bantlı ekleme).
  - Basınca **sadece motorlar** durur. ESP'ler ve kırmızı kart açık kalır.
- **HW-412 kırmızı kart:** LM2596S, **sabit 5 V**, 2 USB-A çıkışı.
  - **IN+** ← A noktası, **IN−** → GND.
  - İki ESP'yi de USB kablosuyla besleyebiliyor. Demoda ESP #2 buradan beslenecek, ESP #1 laptopta olacak.
  - Rocker kapalıyken kart da kapalı.
- **Taban encoder'ı (YT06):** kırmızı → **jak +** (rocker'dan ÖNCE; ileride A noktasına taşınabilir), siyah → **jak −**.
- **Jak (−) vidasında:**
  - BTS #1 B− (kalın)
  - BTS #2 B− (kalın)
  - taban encoder siyahı
  - breadboard **GND sırasına** giden jumper
  - (belki) kırmızı kartın IN−'i

  Diğer bütün GND'ler breadboard'daki **GND sırası** üzerinden gidiyor.
- ⚠️ **Rocker, acil stop ve encoder eklemeleri BANTLI.** Demodan önce **lehim + makaron** yapılacak. Sigorta yuvası da bantlı.

---

## 3. ESP #1 — KONTROL kartı (eski, 38 pinli, CP2102)

**Kartı USB YUKARIDA tut.**
- **Sağ sıra, yukarıdan:** 5V, CMD, D3, D2, 13, GND, 12, 14, 27, 26, 25, 33, 32, 35, 34, VN, VP, EN, 3V3
- **Sol sıra, yukarıdan:** CLK, D0, D1, 15, 2, 0, 4, 16, 17, 5, 18, 19, GND, 21, RX, TX, 22, 23, GND

| Bağlantı | Pin | Yeri |
|---|---|---|
| BTS #1 RPWM | 25 | sağ 11. |
| BTS #1 LPWM | 26 | sağ 10. |
| BTS #1 R_EN + L_EN (breadboard'da ortak satır) | 27 | sağ 9. |
| BTS #1 VCC | 3V3 sırası (ESP #1'in 3V3'ü, sağ 19.) | |
| BTS #1 GND | GND sırası | |
| Tabla motoru (530 RPM) encoder **yeşil C1** | 32 | sağ 13. |
| Tabla motoru encoder **sarı C2** | 33 | sağ 12. |
| Motor encoder **mavi** (VCC) | 3V3 sırası | |
| Motor encoder **siyah** | GND sırası | |
| Motor **kırmızı / beyaz** | BTS #1 M+ / M− (yeşil klemens) | |
| Taban encoder **beyaz (A)** | 18 | sol 11. (bantlı ekleme) |
| Taban encoder **yeşil (B)** | 19 | sol 12. |
| ESP GND | GND sırası | sol 13. |
| Yeşil LED (220 Ω üzerinden) | 21 | sol 14. |
| Sarı LED (220 Ω) | 22 | sol 17. |
| Kırmızı LED (220 Ω) | 23 | sol 18. |
| 12 V algılama (bölücünün M noktası) | 34 | sağ 15. |
| Limit switch'ler (henüz yok) | 13, 14 | sağ 5. ve 8. |

- Encoder pull-up'ları için şimdilik ESP'nin iç dirençleri kullanılıyor (kodda açık). Dış 4,7 kΩ takılmadı.
- **Kullanma:** CLK, D0, D1, CMD, D3, D2 (flash pinleri), 0, 2, 12, 15.

### 12 V algılama bölücüsü (büyük breadboard, oluğun sol tarafı a–e)
`BTS#1 B+ vidası (ince yeşil kablo) → 4,7k → 4,7k → 4,7k → [M] → 4,7k → GND sırası (mavi kablo)`

- **M noktası = 3,05 V** (ölçüldü). M'den **ESP #1 GPIO34**'e ve **ESP #2 D35**'e jumper gidiyor.
- Acil stop'a basınca voltaj BTS kondansatörleri yüzünden **yavaşça** düşüyor. Normal, kodda eşik **11 V**.
- ⚠️ **ESP #1 kapalıyken** M noktası aşağı çekiliyor ve ESP #2 yanlışlıkla "12V yok" görüyor. İki ESP de açıkken sorun yok (güvenli taraf).

---

## 4. ESP #2 — SALLAYICI kartı (yeni, 30 pinli DOIT tipi, başlıkları Zeynep lehimledi)

**Kartı ANTEN YUKARIDA, USB AŞAĞIDA tut.**
- **Sol sıra, yukarıdan:** EN, VP, VN, D34, D35, D32, D33, D25, D26, D27, D14, D12, D13, GND, VIN
- **Sağ sıra, yukarıdan:** D23, D22, TX0, RX0, D21, D19, D18, D5, TX2, RX2(=GPIO16), D4, D2, D15, GND, 3V3

| Bağlantı | Pin | Yeri |
|---|---|---|
| BTS #2 RPWM | D25 | sol 8. |
| BTS #2 LPWM | D26 | sol 9. |
| BTS #2 R_EN + L_EN (ortak satır) | D27 | sol 10. |
| BTS #2 VCC + pot kenar bacağı | **3V3-2 satırı** (ESP #2'nin 3V3'ü, sağ en alt). ⚠️ ESP #1'in 3V3'üyle birleştirilmedi. | |
| BTS #2 GND, ESP #2 GND (sol 14.) | GND sırası | |
| Pot (10k, panel tipi) orta bacak | D34 | sol 4. |
| Pot diğer kenar | GND | |
| Buton (IC177 siyah panel push buton, 2 bacak, kablolar dolanıp bantlı) | D13 ↔ GND | sol 13. |
| 12 V algılama (M noktası) | D35 | sol 5. |
| Taban limit switch'leri (henüz yok) | D14, RX2(16) | |
| Sallayıcı motor (gelmedi) 2 teli | BTS #2 M+ / M− | |

- Besleme: **USB kablosuyla kırmızı karttan.** Laptopsuz çalıştığı test edildi.
- Motorda encoder yok, **D32 / D33 boş.**

---

## 5. Geçen testler ✅

- ESP #1: taban encoder'ı sayıyor (18/19); motor ileri-geri dönüyor ve encoder sayıyor (BTS #1 25/26/27, encoder 32/33).
- Acil stop + rocker: motor çalışırken acil stop → anında duruyor; bırakınca devam; rocker kapalıyken duruyor. Bip testleri, kısa devre kontrolü dahil, geçti.
- LED'ler sırayla yanıyor.
- 12 V algılama: ESP #1 "12V VAR (12,2 V)", acil stop'ta "12V YOK".
- Kırmızı kart 5 V veriyor.
- ESP #2: BTS #2 çıkışı ±6 V (eski test). Sallayıcı kodu (v2):
  - Pot %0–100 okunuyor, PWM 0,29 → 0,60 (~7,3 V ölçüldü).
  - Buton başlat/durdur yapıyor (her basış değiştiriyor).
  - Acil stop'ta "DURDU: 12V yok" ve bırakınca kendiliğinden başlamıyor.
  - Laptopsuz çalışıyor.

---

## 6. Yazılım (Strata_M1_Kod_v2.zip içinde)

- **Arduino ayarları:**
  - Kart: **ESP32 Dev Module**
  - **Upload Speed MUTLAKA 115200.** 921600'de yükleme hep hata veriyor; ayar kart değişince 921600'e geri dönebiliyor.
  - Ubuntu'da port: `/dev/ttyUSB0`
  - Gerekli kütüphane: **ESP32Encoder** (madhephaestus)
- **Strata_M1_Sallayici.ino → ESP #2:** ✅ yüklü ve test edildi.
  - Pot hızı ayarlar (`uMin` 0,25 … `uMax` 0,60), buton başlat/durdur, yumuşak kalkış.
  - Limit switch'e değince hata verip durur; 12 V düşerse durur.
  - Seri komutlar: `basla`, `dur`, `min`, `max`, `yon`, `durum`.
- **Strata_M1_Kontrol.ino → ESP #1:** ⏳ **henüz yüklenemedi** (bkz. Bölüm 8).
  - Kontrol döngüsü 1 kHz, FreeRTOS görevi, çekirdek 0.
  - PID + taban hızından ileri besleme + anti-windup, PWM tavanı 0,60.
  - Modlar:
    - `on`: izolasyon
    - `lock`: tabla tabana kilitli, bina sallanır ("sistem kapalı" demosu)
    - `off`
    - `jog X`
    - `home`: limit switch ile sıfır bulma
    - `zero`, `reset`
  - Ayar komutları: `kp`, `ki`, `kd`, `kff`, `dead`, `max`, `mdir`, `mencdir`, `bencdir`, `limswap`, `hpf on|off`, `kaydet` (NVS'e kaydeder).
  - Çıkış: `out json|plot|off`. Varsayılan, ekip formatında 100 Hz JSON:
    `{"t_ms","src":"m1","x_b_mm","x_s_mm","u","mode","limit","fault"}`
  - LED'ler: yeşil = ON; sarı = OFF / LOCK / JOG; kırmızı = FAULT; kırmızı yanıp sönen = ESTOP.
  - Güvenlik:
    - 12 V < 11 V → ESTOP; 12 V gelince OFF'a geçer, kendiliğinden çalışmaz.
    - |x_r| > 38 mm → FAULT.
    - 0,3 s boyunca takip hatası > 15 mm → FAULT (yön yanlışsa böyle olur).
    - Limit switch → FAULT.
    - Kontrol döngüsü 50 ms durursa → FAULT.
  - Açılışta tabla ve taban **ortada** olmalı (kod o anı sıfır kabul eder); değilse `zero`.
- **TESTLER.txt:** T1–T11 test sırası. Yön testleri: `bencdir`, `mencdir`, `jog 5` ile `mdir`; sonra `lock` / `on`; ayar.
- Kodlar arduino-cli (esp32 core 3.0.7, ESP32Encoder 5.0) ile **hatasız derlendi.** Gerçek kartta kontrol kodu henüz çalıştırılmadı.

---

## 7. Mekanik durum (bilinen kadarı)

- **Masa:** alt raylar, encoder braketi ve encoder idler'ı, sallayıcı motor braketi, 07b masa stopları takılı.
  - Sallayıcı idler'ı krank kararıyla artık gereksiz.
- **Taban:** üst raylar, encoder klempi takılı.
- **Sırada:**
  - Kızak kulakları
  - 530 tabla motoru + tabla idler'ı tabana
  - Stage stopları
  - Arabaların delinmesi (plakada işaretli delik grupları ~22 cm arayla görünüyordu; alt raylar 22 cm, üst raylar 16 cm aralıklı olmalı)
  - Üst tabla 21,5 × 21,5
  - Kayışlar
  - Krank parçalarının baskısı (disk, biyel, kızak bağlantısı)
  - Limit switch tutucusu (henüz tasarlanmadı)
- **Bir araba bozuk**, 4 sağlam araba yeterli.

---

## 8. AÇIK SORUN (şu an)

**ESP #1'e Strata_M1_Kontrol yüklenemiyor.** Upload Speed 115200'e çekildi. Output:
`Warning: Failed to communicate with the flash chip, read/write operations will fail` → `Failed uploading: exit status 2`

- Dün aynı kablolarla birçok kez yükleme yapılmıştı. Zeynep'e göre flash pinleri boş.
- Dünden beri değişenler: ESP #2 + kırmızı kart devreye girdi, M noktası iki ESP'ye bağlandı, yeni USB kablosu alındı. Gevşek bir kablo bulunup düzeltildi, hata devam ediyor.

**Henüz denenmemiş olabilecekler (sırayla):**
1. **Rocker'ı kapat** (12 V, kırmızı kart ve ESP #2 kapanır), sadece laptop USB'siyle yükle.
2. Yükleme için **eski/veri kablosunu** kullan (yeni kablo sadece şarj kablosu olabilir).
3. Upload'a basınca "Connecting..." görününce **BOOT tuşunu basılı tut**.
4. ESP #1'i **tüm jumper'lardan ayırıp** (önce fotoğraf çek) sadece USB ile yükle. Olursa kabloları tek tek geri tak.
   - Şüpheli bağlantılar: ESP'nin 3V3'üne bağlı yükler (BTS VCC, motor encoder mavi) ve sağ sıradaki **GPIO12'ye** (sağ 7.) kayan bir kablo.

---

## 9. Sıradaki işler

1. Bölüm 8'deki yükleme sorununu çöz → `out off`, `durum` → encoder'ları elle çevirip `x_b` ve `x_r` değişiyor mu bak.
2. **Lehim:** rocker, acil stop, encoder eklemeleri, sigorta yuvası, buton (bantlı olanların hepsi).
3. Mekanik hazır olunca TESTLER.txt'deki **T1–T7** (yönler, `jog`, acil stop, `lock`, `on`, ayar → `kaydet`).
4. Motor gelince: 2 teli BTS #2 M+ / M−'ye; krank ile önce **5 mm delik**, pot düşük; motor kalkmazsa `min 0.30`.
5. Limit switch'ler (4 adet; KW12, COM → GND, NO → pin): ESP #1 13 / 14 (tabla), ESP #2 D14 / RX2 (taban). Tutucular tasarlanacak.

---

## 10. Önceden yaşanan hatalar (tekrar olmasın)

- ESP #1'de sağ sıranın 2. pini **CMD**, GND değil. Oraya kablo takınca "flash read err" çıkmıştı.
- Upload hatası: hız **921600** → **115200** yap.
- Sadece şarj eden USB kablosu → kart görünmez.
- Taban encoder'ı 5 V ile çalışmıyor → **12 V** ile besleniyor (çıkışı açık kollektör, ESP güvenli).
- Ölçüm 0 çıkınca ilk bakılacak şey: **rocker açık mı, acil stop bırakılmış mı?**
- Breadboard'da **e ve f arasındaki oluk** iki tarafı ayırır.
- Buton her basışta durumu değiştirir; fazla basınca "çalışmıyor" sanılabilir.
- Motor encoder'ının siyahı GND'ye bağlı değilken sayım yapmaz.

---

## 11. GÜNCELLEME (2 Aralık 13:05) — ESP #1 BOZULDU, B PLANI

- Eski 38 pinli ESP #1, **tüm kablolar sökülüyken bile** yüklemede "Failed to communicate with the flash chip" veriyor. Flash Mode DIO / 40 MHz denendi, olmadı. Muhtemelen açık uçlu bir kablo yüzünden zarar gördü. **Kullanılmıyor.**
- Not: Bu kartta 5V'un yanındaki pin **CMD**'dir; yazısı "GND" gibi görünüyor.
- **Yeni dağılım:**
  - **30 pinli ESP → ESP #1 KONTROL.** `Strata_M1_Kontrol.ino` aynen yüklenir, GPIO numaraları aynı.
  - **ESP32-S3-N16R8 → ESP #2 SALLAYICI.** `Strata_M1_Sallayici_S3.ino` yüklenir. Arduino'da kart **ESP32S3 Dev Module**, "COM" yazan USB-C'den yükle. S3 için derlenip denenmedi; v2'den tek farkı pin numaraları.

### 30 pinli kart = KONTROL (anten yukarıda, USB aşağıda)
| GPIO | Yeri | Bağlantı |
|---|---|---|
| D34 | sol 4. | bölücü M noktası |
| D32 | sol 6. | motor yeşil C1 |
| D33 | sol 7. | motor sarı C2 |
| D25 | sol 8. | BTS #1 RPWM |
| D26 | sol 9. | BTS #1 LPWM |
| D27 | sol 10. | BTS #1 R_EN+L_EN satırı |
| D14 | sol 11. | tabla limit 2 (sonra) |
| D12 | sol 12. | **BOŞ (çok önemli)** |
| D13 | sol 13. | tabla limit 1 (sonra) |
| GND | sol 14. | GND sırası |
| D23 | sağ 1. | kırmızı LED (220 Ω) |
| D22 | sağ 2. | sarı LED (220 Ω) |
| D21 | sağ 5. | yeşil LED (220 Ω) |
| D19 | sağ 6. | taban encoder yeşil (B) |
| D18 | sağ 7. | taban encoder beyaz (A) |
| 3V3 | sağ 15. | 3V3 sırası (BTS #1 VCC + motor mavi) |

D35 artık boş: eski sallayıcı 12 V kablosu S3'e taşınır.

### S3 = SALLAYICI (anten yukarıda, USB'ler aşağıda; hepsi SOL sırada)
Sol sıra yukarıdan: 3V3, 3V3, RST, 4, 5, 6, 7, 15, 16, 17, 18, 8, 3, 46, 9, 10, 11, 12, 13, 14, 5Vin, GND

| GPIO | Yeri | Bağlantı |
|---|---|---|
| 3V3 | sol 1. | 3V3-2 satırı (BTS #2 VCC + pot kenarı) |
| 4 | sol 4. | BTS #2 RPWM |
| 5 | sol 5. | BTS #2 LPWM |
| 6 | sol 6. | BTS #2 R_EN+L_EN satırı |
| 7 | sol 7. | pot orta bacak |
| 17 | sol 10. | buton (diğer bacak GND) |
| 18 | sol 11. | taban limit 1 (sonra) |
| 8 | sol 12. | taban limit 2 (sonra) |
| 9 | sol 15. | bölücü M noktası (12 V algı) |
| 5Vin | sol 21. | (kırmızı kart USB'den beslenecekse USB-C ile, bu pine gerek yok) |
| GND | sol 22. | GND sırası |

S3'te kullanma: 0, 3, 19, 20, 35, 36, 37, 45, 46, 48.

---

## 12. GÜNCELLEME (2 Aralık 13:50) — SON DURUM (Bölüm 11'deki dağılım DEĞİŞTİ)

Zeynep'in tercihiyle dağılım **ters** yapıldı:
- **S3 = KONTROL kartı.** `Strata_M1_Kontrol_S3.ino` yüklü ve ÇALIŞIYOR ✅
  - Pinlerin hepsi SOL sırada: 3V3(1.), 4 RPWM(4.), 5 LPWM(5.), 6 EN(6.), 7 M/12V(7.), 15 motor yeşil(8.), 16 motor sarı(9.), 17 enc beyaz(10.), 18 enc yeşil(11.), 11 yeşil LED(17.), 12 sarı LED(18.), 13 kırmızı LED(19.), GND(22.). Boş: 8 ve 9 (limitler için), 3 ve 46.
  - Arduino: **ESP32S3 Dev Module**, **USB CDC On Boot: Enabled**, Upload Speed 115200, port **/dev/ttyACM0**.
  - Kablo **USB-C↔USB-C** olduğu için "COM" girişi güç almıyor, **"USB"** girişi kullanılıyor.
  - Serial Monitor'de satır sonu **"New Line"** olmalı, yoksa komutlar gitmez.
  - Test: 12V 12,6 okunuyor; iki encoder sayıyor; `jog 5` → x_r = 5,0 mm'de durdu (motor yönü doğru, mdir 1).
- **30 pinli ESP = SALLAYICI** (kablolarına dokunulmadı). ⚠️ Yanlışlıkla üstüne başka kod yüklendi. **`Strata_M1_Sallayici.ino`'yu TEKRAR yükle** (ESP32 Dev Module, /dev/ttyUSB0, 115200).
- ⚠️ **30 pinlinin D35 jumper'ı (M noktası) geçici olarak çıkarıldı.** Sebebi: 30 pinli kapalıyken M noktasını aşağı çekiyor ve S3 ESTOP'a düşüyor. Sallayıcı kodu yüklenip 30 pinli kırmızı karttan beslenince **geri takılacak.** İki kart da açıkken sorun yok.
- Bozuk eski 38 pinli ESP kullanılmıyor.

**Sıradaki:**
1. S3'te `jog -5`, `jog 0`, `off`, `kaydet`.
2. 30 pinliye sallayıcı kodunu yükle → kırmızı karttan besle → D35'i geri tak → pot/buton/acil stop testi.
3. Lehimler.
4. Mekanik hazır olunca TESTLER.txt T1–T7.

Not: TESTLER.txt'deki pin anlatımları eski karta göre. Kontrol kartı artık S3, pinler yukarıda.

---

## 13. 2 Aralık akşamı — Kararlar ve motor gelince yapılacaklar

- **Lehim demodan SONRAYA ertelendi.** Demo breadboard + bantlı eklemelerle yapılacak.
  - Pertinaks çizimleri (Pertinaks_Kart1_S3.png, Pertinaks_Kart2_30pin.png, Kart2_Foto_Uzerinde.jpg) sonrası için hazır.
  - Alınacaklar: 3× 40'lık dişi, 2× 40'lık erkek pin şeridi, ~1 m 22–24 AWG tek damarlı tel.
- Breadboard'da GND-3 satırı (S3 GND, LED'ler, bölücü sonu, kırmızı kart IN−) ana GND sırasına jumper'la bağlandı ✅
- BTS #1 VCC → S3 3V3'e bağlandı ✅ (önceden boştaydı).
- ESP-NOW / kablosuz haberleşme konuşuldu: demodan önce YAPILMAYACAK.

### Motor (319 RPM, encoder'sız) gelince
1. Rocker kapalı → 2 teli BTS #2 **M+ / M−**'ye (yön önemli değil; ters dönerse seri komut `yon`).
2. Krank takmadan test: pot en düşük, buton → motor dönmeli. Kalkmıyorsa `min 0.30`.
3. Montaj: 01 braketi masa köşesine, krank diski mile, biyel → kızak. **Önce 5 mm delik.**
4. Krankla test: pot düşükten yavaşça artır. Gerçek frekans: S3'te `durum` → `f_taban`. Bina en çok hangi frekansta sallanıyorsa (rezonans) not al.
5. Demo provası: `lock` (bina sallanır) ↔ `on` (bina sabit). Motor / BTS ısınmasını elle kontrol et.

---

## 14. 3 Aralık durumu
- Sabah: S3'te jog ±5 çalıştı. 5 mm'de ±0,2 mm küçük salınım var (dişli boşluğu); denemek için `ki 0.05`, mekanik takılınca yeniden ayar.
- Sallayıcı (pot/buton/BTS#2) ve acil stop testleri geçti. Raylardaki bilye sorunu çözüldü.
- 18:57: **319 RPM sallayıcı motor geldi**, BTS #2'ye bağlandı (bantlı), pot ve butonla dönüyor ✅
- SIRADA: motoru 7 numaralı brakete (01) tak → krank diski / biyel / kızak (5 mm delik) → kayışlar (encoder 4-5-6, tabla 1-2-3) → TESTLER T1–T7 → bina ağırlıkları → demo provası.
- Demo başlangıç listesi: adaptör takılı → rocker açık → acil stop bırakık → 30 pinli kırmızı kartta → S3 laptopta (/dev/ttyACM0, New Line) → `out off`, `durum` → sarı LED.

---

## 15. 4 Aralık (demo günü) — kod değişiklikleri ve YAPILACAKLAR
- S3 kontrol koduna eklendi: `sin A F` (tabla ±A mm, F Hz sürekli), `tek D F` (0 ile D mm arası), yanlış "kontrol dongusu durdu" hatası düzeltildi (açılışta yanlışlıkla FAULT veriyordu).
- 530 motor braketi (01) kırıldı, yeniden basıldı (v5 STL, PETG, 4 duvar, %40).
- ⏰ **YAPILACAK (Zeynep istedi):** hareket sınırını büyütmek. Kodda `REF_LIMIT = 35` ve `SOFT_LIMIT = 38` (sabitler bölümü), `sin`/`tek` komutlarında `clampf(..., 30)`. Stoplar ±43,5 mm → en fazla REF_LIMIT 40, SOFT_LIMIT 42.

## 16. 16 Aralık 2026 — Sallayıcı motor arızası ve pot pini değişikliği
- GB37-520 (319 RPM) motor, brakete takılan **uzun vida dişli kutusuna dayandığı için** kilitlendi (ses geliyor, mil dönmüyor). Vida çıkarıldı, motor doğrudan 12V'de çalıştırılınca açıldı, şu an sağlam.
- **Kural:** Motor yüzüne en fazla **M3 × 6 mm** vida, sonuna kadar sıkma.
- 30 pinli ESP'nin **D34** ADC girişi bozuldu (pinde 3.3 V var, okuma %13'te kalıyor). **Pot orta bacağı artık D32'de**; `Strata_M1_Sallayici.ino` içinde `PIN_POT = 32`.

## 17. 17 Aralık 2026 — İvme modu (hocanın isteği)
- Hoca: "mesafeye göre değil, üst katın ivmesine göre karar versin."
- Yeni kod: `Strata_M1_Kontrol_S3_Ivme.ino` (eski komutların hepsi + `ivme`, `ikal`, `kv`, `kc`, `ifc`, `ieksen`, `iyon`).
- 2 × MPU6050 (GY-521): SDA → GPIO10 (sol sıra yukarıdan 16.), SCL → GPIO14 (20.), VCC → 3V3, GND → GND.
  Üst kat sensörü AD0 boş (0x68), taban sensörü AD0 → 3V3 (0x69). Şema: `Ivme_Baglanti.png`.
- `ivme` modu taban encoder'ına ihtiyaç duymaz: üst kat ivmesi → (süzülmüş integral) hız → tabla bu hızı sıfırlayacak yönde sürülür ("skyhook"); motor encoder'ı tablayı ortada tutar.
- Sıra: bağla → `durum` (ust VAR taban VAR) → sensörleri sabitle → `zero` → `ikal` → `kaydet` → sallayıcı aç → `lock` ile karşılaştır, `ivme`.
- DİKKAT: Lab bilgisayarındaki kodda REF_LIMIT/SOFT_LIMIT 200 yapılmıştı; 35/38'e geri alınmalı (yeni dosyada 35/38).
- Taban encoder'ı sayım yapmıyor (x_b ≈ 0): kasnak set vidası / encoder'ın sabit tahtaya, kayış tutucunun tabana bağlı olduğu kontrol edilecek.

## 18. 18 Aralık 2026 — Kart 2 (sallayıcı) pertinaksa lehimlendi
Koordinatlar = pertinaksın BAKIR yüzündeki harf (A–U) ve sayı (01–48).
- Dişi başlık: K33–K43 (11'li, VIN→D35), U33–U42 (10'lu, 3V3→D19). K33 = VIN (boş), U33 = 3V3, K34 = GND.
- Erkek şerit: I33–I48 (sadece köprülüler kullanılır). L_EN: H38.
- Köprüler: K35–I35 (D13 buton), K38–I38–H38 (D27 R_EN/L_EN), K39–I39 (D26 LPWM), K40–I40 (D25 RPWM), K42–I42 (D32 pot), K43–I43 (D35 M).
- 3V3 sırası A27–C27 (+D27), GND sırası A30–D30 (+E30). T1: T33/U33 → E27 (siyah tel ama 3V3!). T2: L34/K34 → F30.
- Testler: bip OK, ESP takılıyken A27–A30 = 3.3 V ✅. Limit switch kullanılmıyor (I37, D24 boş).
- YARIN: pot ve buton tellerle doğrudan karta: pot orta → H42 (↔I42), pot kenar → F27 (↔E27), pot diğer kenar → G30 (↔F30), buton → H35 (↔I35) ve H30 (↔G30).
- Kart 1 için: 3 × 1x40 DÜZ dişi header (2.54 mm) + 40'lı dişi-dişi jumper alınacak.
