# Digital Twin and Analytics'in diğer modüllerden beklentileri

English: [EXPECTATIONS.md](EXPECTATIONS.md)

Son güncelleme 4 Aralık 2026. Bu bir öneri, kesin sözleşme değil. Bir modülün
haklı bir sebebi varsa alan adları değişebilir; bize haber verin, kendi
tarafımızı uyarlarız.

Digital Twin and Analytics veriyi sadece **okur**. Yapıyı canlı gösterir, denemeleri
kaydeder ve stabilizatör kapalı (OFF) ile açık (ON) durumu karşılaştırır. Motora
ya da sensörlere hiçbir komut göndermez. Dashboard kapalıyken de diğer bütün
modüller çalışmaya devam etmelidir.

---

## 1. Nasıl birlikte çalışmayı planlıyoruz

### 1.1 Herkes için tek bir veri gönderme yolu

- Her modül küçük bir **TCP sunucusu** çalıştırır ve verisini satır satır
  gönderir: **her satırda bir JSON nesnesi** (NDJSON), UTF-8, `\n` ile biter.
- Dashboard her modüle istemci olarak bağlanır; bağlantı koparsa kendisi yeniden
  bağlanır.
- Portlar: **M1 → 5001, M2 → 5002, M3 → 5003**. Bütün modüller aynı bilgisayarda
  ya da aynı yerel ağda.
- Gönderim bize bağlı olmamalı: dashboard bağlı olsa da olmasa da ölçüm devam eder.

### 1.2 Her kaydın uyduğu kurallar

| Kural | Neden |
|---|---|
| `t_ms`: cihazın kendi **monotonik** saatinden milisaniye (asla duvar saati değil); değer gönderildiğinde değil, ölçüldüğünde alınır | bütün modülleri tek bir zaman çizgisine koyuyoruz |
| `sequence`: her kayıtta +1, 0'dan başlar | kaybolan, tekrarlanan ve sırası bozulan veriyi yakalıyoruz |
| Eksik ya da güvenilmeyen değer `null`, `"valid": false` ve bir `reason` ile gönderilir | `0` ya da önceki değer gerçek ölçüm gibi görünürdü |
| Birimler: yer değiştirme **mm**, ivme **m/s²** | arada gizli dönüşüm olmasın |
| **+X her modül için aynı fiziksel yön** | yoksa katlar birbirine ters hareket ediyormuş gibi görünür |
| Bağlanınca ve birkaç saniyede bir `status` kaydı; bir şey değiştiğinde `event` kaydı | dashboard her kaynağın sağlığını gösteriyor |

### 1.3 Saatlerin eşlenmesi

Her cihazın kendi saati var; kameradaki 1250 ms ile IMU kartındaki 1250 ms aynı an
değil. Grubun bunlardan birini seçmesi gerekiyor (birlikte de kullanılabilir):

1. **Aynı bilgisayar:** bütün yayıncı programlar tek bir laptopta çalışır ve onun
   monotonik saatini kullanır. En basiti.
2. **Senkron vuruşu:** her denemenin başında base'e bir kez vurulur. Darbe kamera
   ve IMU verisinde görünür, onu hizalarız.
3. **Saat sorgusu:** biz `{"type":"time_request","nonce":"..."}` göndeririz,
   modül hemen o anki `t_ms` değeriyle cevap verir. Gidiş-dönüşten farkı tahmin
   ederiz.

Biri kararlaştırılana kadar dashboard bu akışları "unmapped" olarak işaretler ve
modüller arası karşılaştırmaya almaz.

### 1.4 OFF/ON denemeleri (kayıtlar)

Nihai sonuç şöyle üretilir:

1. Operatör dashboard'da bir kayıt açar (**Create new record**).
2. **OFF koşusu:** M1 sarsıntı programını stabilizatör KAPALI çalıştırır, biz kaydederiz.
3. **ON koşusu:** M1 **aynı programı** stabilizatör AÇIK çalıştırır, biz kaydederiz.
4. Dashboard iki koşuyu sarsıntının başladığı anda hizalar, uzun olanı kısaya
   göre keser ve katların RMS hareketini karşılaştırır. İki koşunun base
   girdisini sonucun yanında gösterir. Girdiler %25'ten fazla farklıysa, girdi
   programları farklıysa ya da M1 koşunun etiketinden farklı bir stabilizatör
   durumu bildirdiyse uyarır.

Dashboard bir koşuyu sadece OFF ya da ON diye etiketler. Stabilizatörü açıp
kapatmak M1'in işi.

### 1.5 Entegrasyon adımları

1. Her modül bize gerçek çıktısından **30 saniyelik örnek bir dosya** (gönderildiği
   haliyle ham satırlar), host ve port bilgisi gönderir.
2. Okuyucumuzu yazar ya da uyarlar, o dosyayla test ederiz. Diğer modülün
   klasöründe hiçbir şey değiştirilmez.
3. Aynı ağda canlı test: bağlanırız; hız, boşluk ve zamanlamayı kontrol ederiz.
4. Demodan önce bütün modüllerle baştan sona bir OFF/ON provası.

Sorular ve format değişiklikleri için Semih ya da Enes'e yazın. Format değişirse
örnek dosyayı da güncelleyin. Bir şey kararlaştırıldığında bu dosya güncellenir.

---

## 2. Modül 1 (stabilizatör ve sarsıntı)

Sarsıntıyı M1 üretiyor ve stabilizatörü M1 çalıştırıyor. Bu yüzden "yapıyı ne
salladı" ve "stabilizatör açık mıydı" sorularının asıl kaynağı M1.

### 2.1 Durum kaydı, saniyede 20–50 kez, port 5001

```json
{"type":"status","schema_version":1,"source":"m1","trial_id":"none",
 "sequence":812,"t_ms":40612.5,"timing_basis":"device_monotonic",
 "control_state":"ON","stage_relative_x_mm":-1.84,
 "limit_flags":[],"fault":null}
```

| Alan | Anlamı |
|---|---|
| `control_state` | `"ON"`, `"OFF"` ya da `"FAULT"`. Asla tahmin edilmez: durum bilinmiyorsa `"UNKNOWN"` |
| `stage_relative_x_mm` | stage'in base'e göre konumu, mm; ölçülmüyorsa `null`. İsteğe bağlı, ama stabilizatörün yaptığını binanın tepkisinden ayırmamızı sağlar |
| `limit_flags` | ör. stage hareket sınırına dayandığında `["stroke_saturated"]` |
| `fault` | `null` ya da `"motor_overcurrent"` gibi kısa bir metin |

### 2.2 Sarsıntı programı olayları

Sarsıntı başladığında ve bittiğinde birer kez gönderilir:

```json
{"type":"event","schema_version":1,"source":"m1","t_ms":41000.0,
 "kind":"shake_started",
 "program":{"program_id":"sine_10mm_0p7hz","waveform":"sine",
            "amplitude_mm":10,"frequency_hz":0.7,"duration_s":20}}
{"type":"event","schema_version":1,"source":"m1","t_ms":61000.0,"kind":"shake_stopped"}
```

Bunlarla (a) OFF ve ON koşularının aynı girdiyi aldığını kontrol edebiliriz,
(b) iki koşuyu base sinyalinden tahmin etmek yerine tam sarsıntının başladığı ve
bittiği anlardan kesebiliriz.

Stabilizatör değiştirildiğinde `{"kind":"control_changed","control_state":"OFF"}`,
sınıra dayanıldığında ya da arıza olduğunda `limit_reached` / `fault` olayları da
gönderilmeli.

### 2.3 M1'den öğrenmemiz gerekenler

- [ ] Sarsıntı sabit bir program mı (hangileri: sinüs, frekans taraması, kayıtlı
      deprem)? Aynı program OFF ve ON koşuları için birebir tekrarlanabiliyor mu?
- [ ] M1 yukarıdaki durum kaydını ve iki sarsıntı olayını gönderebilir mi?
- [x] Stage'in mutlak konumu: kameranın `FLOOR_1` marker'ı (kat 1 stage'e sabit).
      M1'den `stage_relative_x_mm` gelirse ikinci bir görüş olarak yine faydalı.
- [ ] Stage hareket sınırı (mm) ve kontrolcünün güncelleme hızı
- [ ] Bir OFF ve bir ON bölümü içeren 30 saniyelik örnek dosya

M1'in formatı kararlaştırılana kadar live modda stabilizatör `UNKNOWN` olarak
(asla OFF olarak değil), bir koşunun girdisi de "set by Module 1, not reported"
olarak görünür.

---

## 3. Modül 2 (IMU sensörleri)

### 3.1 Sensörler ve yerleşim

X ekseninde dört ivmeölçer, kendi başına hareket eden her katmanda bir tane.
Makette **kat 1 stabilizatör platformuna (stage) sabit**, yani ikisi tek bir
katman: "stage / floor 1". Bir sensör ikisini birden ölçer.

| `id` | Takıldığı yer | Neden |
|---|---|---|
| `BASE` | alttaki sarsılan taban | girdi; her sonuç buna göre karşılaştırılır |
| `STAGE` | stage / kat 1 (tek rijit katman) | binanın gerçekte aldığı hareket; stabilizatörü yapıdan ayırır |
| `FLOOR_2` | ikinci kat | yapının ortası |
| `FLOOR_3` | çatı | asıl sonuç |

Ayrı bir `FLOOR_1` sensörü yok, çünkü `STAGE` ile aynı şeyi ölçerdi. Bir kez
ikisi birden takılıp kısa bir test yapılırsa ve iki sinyal gürültü seviyesinde
aynı çıkarsa, stage ile kat 1'in gerçekten tek parça hareket ettiği kanıtlanmış olur.

Dördü de **+X için aynı yönü** gösterir (yapıyı hafifçe +X yönüne it: dördü de
aynı işaretle sıçramalı), katmanlarının ortasına lastik ya da boşluk olmadan sıkı
sabitlenir, mümkünse aynı model ve aynı ayarlarla kullanılır.

### 3.2 Zamanlama

- Dördü **tek döngüde** okunur ve tek bir `t_ms` paylaşır. Ayrı saatleri olan ayrı
  kartlardaysa her kart kendi `source` adını alır (`m2_imu_a`, `m2_imu_b`) ve
  durum kaydında bu belirtilir.
- En az **100 Hz** (200 Hz tercih), sabit hızda.
- Deneme başındaki senkron vuruşu (bölüm 1.3) filtrelenip kaybolmamalı.
- İsteğe bağlı ama faydalı: bölüm 1.3'teki gibi `time_request`'e cevap vermek.

### 3.3 Ölçüm kaydı, port 5002

```json
{"type":"measurement","schema_version":1,"source":"m2_imu","trial_id":"none",
 "sequence":18342,"t_ms":183420.512,"timing_basis":"device_monotonic",
 "sensors":[
   {"id":"BASE",    "ax_m_s2": 0.412, "valid":true,  "reason":"ok"},
   {"id":"STAGE",   "ax_m_s2":-0.051, "valid":true,  "reason":"ok"},
   {"id":"FLOOR_2", "ax_m_s2": 0.087, "valid":true,  "reason":"ok"},
   {"id":"FLOOR_3", "ax_m_s2": null,  "valid":false, "reason":"saturated"}]}
```

- `ax_m_s2`: X ivmesi **m/s²** cinsinden (g değil, ham sayım değil), **yerçekimi
  çıkarılmış** (açılışta duruşta ölçülen sapma çıkarılır). Geçersizse `null`.
- Dört sensör de **her** kayıtta bulunur, arızalı olan bile.
- `reason`: `"ok"`, `"saturated"`, `"read_error"`, `"disconnected"` ya da
  `"not_calibrated"`. Ölçüm sınırındaki değer kırpılmış sayı olarak değil, `null`
  + `"saturated"` olarak gönderilir.
- `t_ms` en az 0,1 ms çözünürlükte. 200 Hz'in üstünde en fazla 50 ms'lik döngü
  `"samples":[{sequence,t_ms,sensors}, ...]` olarak tek satırda toplanabilir.

### 3.4 Durum ve olaylar

Bağlanınca ve 2 saniyede bir:

```json
{"type":"status","schema_version":1,"source":"m2_imu","t_ms":183421.0,
 "state":"ok","sample_rate_hz":200,"full_scale_g":4,
 "gravity_removed":true,"bias_m_s2":{"BASE":0.031,"STAGE":-0.012,"FLOOR_2":0.004,"FLOOR_3":0.019},
 "x_axis":"+X points toward the camera","filters":"none",
 "clock":"device_monotonic, single board","dropped_lines":0,"firmware":"m2-0.1.0"}
```

`filters` sensörün ya da yazılımın uyguladığı her filtreyi (dahili bant genişliği
dahil) yazar ya da `"none"` der. Olaylar (sadece değişince): `sensor_lost`,
`sensor_recovered`, `saturation_start`, `saturation_end`, `clock_reset`,
`config_changed`. Örnek:
`{"type":"event","schema_version":1,"source":"m2_imu","t_ms":183500.2,"kind":"sensor_lost","sensor_id":"FLOOR_2","reason":"I2C read timeout"}`.

Yasak olanlar: eksik okuma yerine `0` ya da tekrar eden değer göndermek; zaman
damgasını gönderme anında ya da duvar saatiyle almak; `sequence`/`t_ms`'i
`clock_reset` olayı olmadan sıfırlamak; hıza ya da yer değiştirmeye integral
almak; bildirilmemiş filtre, eksen değişikliği ya da işaret çevirme.

### 3.5 Örnek dosyayı göndermeden önce kendi kontrolünüz

Yayıncıyı çalıştırın, sonra aynı makinede bu betiği çalıştırın (Python 3.8+,
kurulum gerekmez). 5 saniye okuyup yukarıdaki kuralları kontrol eder:

```python
import json, socket, sys, time
HOST, PORT, SECONDS = "127.0.0.1", int(sys.argv[1]) if len(sys.argv) > 1 else 5002, 5
IDS = {"BASE", "STAGE", "FLOOR_2", "FLOOR_3"}
s = socket.create_connection((HOST, PORT), timeout=3); f = s.makefile("r", encoding="utf-8")
end, errors, meas, status, last_seq, last_t = time.time() + SECONDS, [], 0, 0, None, None
def err(m):
    errors.append(m)
while time.time() < end:
    line = f.readline()
    if not line: err("connection closed"); break
    if not line.endswith("\n"): err("line not newline-terminated")
    try: r = json.loads(line, parse_constant=lambda c: err(f"non-JSON constant {c}"))
    except ValueError as e: err(f"invalid JSON: {e}"); continue
    if r.get("type") == "status": status += 1; continue
    if r.get("type") != "measurement": continue
    cycles = r["samples"] if "samples" in r else [r]
    for c in cycles:
        meas += 1; seq, t = c.get("sequence"), c.get("t_ms")
        if not isinstance(seq, int) or not isinstance(t, (int, float)): err("missing sequence/t_ms"); continue
        if last_seq is not None and seq != last_seq + 1: err(f"sequence jump {last_seq}->{seq}")
        if last_t is not None and t <= last_t: err(f"t_ms not increasing {last_t}->{t}")
        last_seq, last_t = seq, t
        got = {x.get("id") for x in c.get("sensors", [])}
        if got != IDS: err(f"sensors {sorted(got)} != {sorted(IDS)}")
        for x in c.get("sensors", []):
            v, ok = x.get("ax_m_s2"), x.get("valid")
            if ok and not isinstance(v, (int, float)): err(f"{x.get('id')}: valid but value {v!r}")
            if not ok and v is not None: err(f"{x.get('id')}: invalid but value {v!r} (must be null)")
            if ok and abs(v) > 200: err(f"{x.get('id')}: {v} m/s2 - wrong unit?")
rate = meas / SECONDS
if status == 0: err("no status record received")
if rate < 100: err(f"rate {rate:.0f} Hz < 100 Hz")
print(f"{meas} cycles, {rate:.0f} Hz, {status} status records")
print("PASS" if not errors else "FAIL\n" + "\n".join(sorted(set(errors))[:20]))
```

Donanım üzerinde elle: duruşta dördü de 0 m/s² civarında kalır; base'e bir vuruş
önce `BASE`'te, sonra diğerlerinde sıçrama yapar; bir sensörü çıkarınca o `null`
olur ve `sensor_lost` gönderilir, diğerleri devam eder.

### 3.6 Gelenler ve açık kalanlar

M2'nin ilk kaydı (`test-data/m2/imu_capture.ndjson`, 18,6 sn) bu bölüme uyuyor:
ölçüm ve durum kayıtları, 100 Hz, ±4 g, yerçekimi çıkarılmış, MPU-6500'ün dahili 92 Hz
alçak geçiren filtresi `filters` alanında belirtilmiş, tek kart ve tek saat.
Okuyucumuz bu kaydı panelde oynatıyor (Replay → Module 2 · IMU). Yalnızca `BASE`
bağlıydı; ilk saniye `not_calibrated`, sonra `ok` geldi. Kayıtta `BASE`, `STAGE`,
`FLOOR_1`, `FLOOR_3` adları kullanılmış; anlaşılan set `BASE`, `STAGE`, `FLOOR_2`,
`FLOOR_3` (ayrı bir `FLOOR_1` yok, bkz. 3.1) ve M2'ye bu söylendi.

- [x] Kayıt formatı, örnekleme hızı, ölçüm aralığı ve filtre
- [ ] Dört sensör bağlı ve anlaşılan adlarla
- [ ] +X yönü donanımda kontrol edildi (kayıtta `"x_axis":"not yet defined"` yazıyor)
- [ ] Port 5002'den canlı gönderim (okuyucumuz hazır; dört sensör çalışınca canlı
      moda bağlıyoruz)
- [ ] Dört sensörle, bir senkron vuruşu içeren 30 saniyelik kayıt

---

## 4. Modül 3 (kamera)

Okuyucumuz M3'ün önerisindeki formata göre yazıldı ve onunla test edildi. Her
kamera karesi için bir kayıt, port **5003**:

```json
{"type":"measurement","schema_version":1,"source":"cv_live","frame_id":1203,
 "t_ms":40100.0,"timing_basis":"device","status":"ok",
 "markers":[{"name":"BASE","id":10,"x_mm":3.21,"confidence":0.97,"valid":true,"reason":"ok"},
            {"name":"FLOOR_1","id":21,"x_mm":4.02,"confidence":0.95,"valid":true,"reason":"ok"}],
 "events":[]}
```

- Markerlar: **BASE, FLOOR_1, FLOOR_2, FLOOR_3**, mm cinsinden işaretli X yer
  değiştirmesi.
- Kat 1 stage'e sabit olduğu için `FLOOR_1` marker'ı (ID 21) "stage / floor 1"
  katmanının konumudur. Stage'in mutlak konumunu verir, ekstra marker gerekmez.
- Görünmeyen marker atlanmaz, `valid:false` ve bir sebeple gönderilir.
- `reference_lost` o karedeki bütün değerleri geçersiz yapar (bugün böyle
  davranıyoruz, lütfen onaylayın).

Gelenler: videodan beş test koşusu (`M3-computer-vision/results/`, `test-data/m3/`
klasörüne kopyalandı ve Replay → Module 3 · camera'dan oynatılabiliyor): durgun,
bilinen hareket, hızlı hareket, kat marker'ı kaybı, referans marker'ı kaybı. Beşi de
okuyucumuzda tek bir kayıt reddedilmeden okunuyor. Bulgular:

- Saniyede 30 kare; `t_ms` videonun başından sayılıyor
  (`"timing_basis":"video_timestamps"`), yani kameranın zamanının diğer modüllerle
  eşleştirilmesi gerekiyor (senkron vuruşu ya da aynı bilgisayar, bölüm 1.3).
- Hızlı hareket koşusunda hareketin büyük kısmı marker'lar geçersizken oluyor
  (hareket bulanıklığı), yani hızlı sarsıntı iyi ölçülemiyor. Daha kısa pozlama ya
  da daha fazla ışık işe yarar.
- Ölçüm kayıtlarının içindeki olaylar (`{"type":"marker_lost","id":10,...}`) M3'ün
  önerisine uyuyor ve okuyucumuz bunları panel olaylarına çeviriyor. Ayrı
  `events.jsonl` dosyası aynı olayları tutuyor; bize gerekmiyor.
- Henüz canlı gönderim yok: M3'ün README'si Modül 4'e TCP bağlantısını yapılmadı
  olarak listeliyor.

M3 ile açık konular:

- [x] Kayıt formatı: önerideki format, olduğu gibi okunuyor
- [x] Kare hızı: 30 fps (videodan)
- [ ] Port 5003'ten canlı gönderim
- [ ] Sıfır noktası nasıl alınıyor: her deneme başında mı, sabit bir referansa göre mi?
- [ ] Kare çekiminden kaydın gönderilmesine kadar geçen gecikme
- [ ] Hızlı sarsıntıda hareket bulanıklığı

---

## 5. Bütün grubun vermesi gereken kararlar

- [ ] Saat eşleme: aynı bilgisayar, senkron vuruşu ya da saat sorgusu (bölüm 1.3)
- [ ] +X'in fiziksel yönü, yazılı olarak ve düzenek üzerinde işaretli
- [ ] Demo laptopu için portlar ve host adresleri
- [x] Stage'in mutlak konumu: kat 1 stage'e sabit olduğu için M3'ün `FLOOR_1` marker'ı
- [ ] OFF/ON denemelerinde kullanılacak sarsıntı programları

## 6. Bizim tarafta şu an çalışanlar

Diğer modüller bugün neyle test edebileceğini bilsin diye:

- Tek bir yerel dashboard'da mock simülasyon, replay ve live mod (`python3 -m app`)
- Test edilmiş canlı M3 okuyucusu; M1 ve M2 bağlantıları açık, ham olarak
  kaydediliyor
- Bölüm 3'teki formatı okuyan M2 okuyucusu; bugün replay'de kullanılıyor, canlıya hazır
- Diğer modüllerin test çıktıları (`test-data/`) Replay'de listeden seçiliyor; her
  modül kendi verisini panelde görebiliyor
- Kayıtlar: OFF ve ON koşuları `records/` altında birlikte saklanıyor; oynatılıyor,
  sarsıntı başlangıcında hizalanıyor, aynı uzunluğa kesiliyor ve uyarılarla
  karşılaştırılıyor
- Mock simülasyondan üretilmiş, her yerde mock olarak işaretli örnek bir kayıt
  (`records/example_mock`)
- 165 otomatik test ve bağımsız bir doğrulama raporu
