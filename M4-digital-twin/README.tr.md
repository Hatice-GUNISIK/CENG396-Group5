# Digital Twin and Analytics

English: [README.md](README.md)

**Sorumlular:** Semih Çakır ve Enes Taha Kılıç
**Durum (4 Aralık 2026):** Üç modlu, çalışan yerel panel: mock simülasyon, replay ve
canlı. Canlı mod bugün Modül 3'ü okuyabiliyor. Modül 2'nin dosya formatı replay'de
okunuyor (canlı bağlantısı bilerek henüz kurulmadı); Modül 1'in formatı henüz belli
değil. Diğer modüllerin gerçek test çıktıları panelde bir listeden seçilip
oynatılabiliyor. Aynı sarsıntıyla yapılmış iki koşudan oluşan OFF/ON kayıtları
alınabiliyor, oynatılabiliyor ve karşılaştırılabiliyor. Mock simülasyon maketi üç
gerçek deprem kaydıyla sarsabiliyor. Hiçbir yerde fiziksel ölçüm yapıldığı iddia
edilmiyor.

Kısa kılavuzlar: [USAGE.tr.md](USAGE.tr.md) (nasıl çalıştırılır, nasıl kullanılır),
[EXPECTATIONS.tr.md](EXPECTATIONS.tr.md) (M1, M2 ve M3'ten beklediklerimiz ve nasıl
koordine olmayı planladığımız) ve [TODO.tr.md](TODO.tr.md) (eksikler).
**Tasarım temeli:** 5 Kasım 2026 planlama paketi. Uygulama 25 Kasım 2026'da başladı.

Digital Twin and Analytics ölçümleri ve kontrol durumunu alır, zamanlarını ortak bir zamana oturtur,
ölçüme dayalı yapı görünümünü günceller, grafikleri ve deneme metriklerini gösterir.
Ham kamera görüntüsü okumaz, IMU kalibre etmez, motor döngüsünü kapatmaz.

> **Bu panel motora veya güvenlik sistemine hiçbir komut göndermez.** Kontrol rozeti
> sadece kaynağın bildirdiği durumu gösterir. Fiziksel bir ON/OFF arayüzü için Modül 1
> ile açıkça anlaşılmış, güvenli bir komut sözleşmesi gerekir.

## Çalıştırma

Python 3.10 veya üstü ve standart kütüphane yeterli. `pip install` yok,
`npm install` yok, internet ve bulut hesabı gerekmiyor.

```sh
# bu klasörden (M4-digital-twin/)
python3 -m app
# sonra http://127.0.0.1:8765 adresini açın
```

```sh
python3 -m app --control off --amplitude 14        # mock M1 kontrolü OFF bildirir
python3 -m app --waveform maras2023 --amplitude 10  # gerçek deprem kaydı
python3 -m app --waveform chirp --fault marker-loss --fault imu-dropout
python3 -m app --replay test-data/m3/Hizli_Hareket.jsonl  # M3'ün gerçek test çıktısı
python3 -m app --replay test-data/m2/imu_capture.ndjson   # M2'nin gerçek IMU kaydı
python3 -m app --replay examples/cv_mock.jsonl     # M3 formatındaki örneği oynat
python3 -m app --replay examples/normalized_mock.jsonl --speed 0.5
python3 -m app --port 9000 --records-root ~/strata-records --verbose
python3 -m app --autostart                          # Space beklemeden hemen başla
python3 -m app --config my-config.json
python3 -m app --live --m3 127.0.0.1:5003           # gerçek kamera akışını oku
```

Dalga şekli, genlik, frekans, mock kontrolcünün kazancı ve gecikmesi ve altı arıza,
panel çalışırken arayüzden de değiştirilebilir. Replay modunda dosya bir listeden
seçilir (`test-data/` ve `examples/`), yol yazmak gerekmez; göreli bir yol, sunucu
nereden başlatılırsa başlatılsın bu klasöre göre okunur. Simülasyon Space'e (ya da ▶'ye)
basılana kadar t = 0'da bekler. Sonra Space duraklatır ve devam ettirir, R (ya da ↺)
t = 0'a döner, F sunum modunu açıp kapatır.

Bağımsız test paketini çalıştırıp kabul raporunu yazmak için:

```sh
python3 tools/run_verification.py                    # 19 senaryo ve OFF/ON çifti
python3 tools/run_verification.py --list             # her senaryo ne yapıyor
python3 tools/run_verification.py --scenario S11 --verbose
python3 tools/run_verification.py --out ~/strata-trials/verification --json
```

Birim testleri:

```sh
python3 -m unittest discover -s tests -t . -v        # 165 test
```

Daha uzun bir sentetik örnek dosya üretmek için (repodakiler sadece 0-500 ms):

```sh
python3 tools/make_fixture.py --seconds 30 --control off --loss-start 12 --out /tmp/off.jsonl
python3 tools/make_fixture.py --seconds 30 --control on  --loss-start 12 --out /tmp/on.jsonl
python3 -m app --replay /tmp/on.jsonl
```

Eski replay aracı değişmedi, hâlâ kullanılabilir:

```sh
python3 tools/replay.py examples/cv_mock.jsonl --speed 2
```

## Panel bugün neler yapıyor

| Alan | Durum |
|---|---|
| 3D yapı görünümü | Düzeneğin 360° döndürülüp zoom yapılabilen 3D modeli: masa, taban, "stage / floor 1" katmanı (kat 1 stage'e sabit: M3'ün FLOOR_1 marker'ı ya da M1'den `xs = xb + xr`), kat 2 ve çatı, ölçülen X konumlarıyla hareket eder; kamera marker'ları ve IMU noktaları çizili. Verisi olmayan katman kesikli çerçeveyle çizilir, tahminle doldurulmaz. Geometri ve hareket sınırları temsilîdir |
| Kamera + IMU birleştirme | Her katman için M3'ün kamera konumu ve M2'nin ivmesi tek bir yer değiştirmede birleştirilir (`app/fusion.py`): kamera kareleri arasında IMU'nun iki kez integrali alınır, her kamera karesi konumu düzeltir ve IMU'nun sabit sapmasını (bias) öğrenir. 3D görünüm birleşik konumu gösterir. "Camera + IMU fusion" kartı seçilen katman için kamerayı, tek başına iki kez integrali alınmış IMU'yu ve birleşik değeri çizer; her birinin kameraya RMS farkını ve öğrenilen sapmayı yazar. Ayrıntı aşağıda "Kamera + IMU birleştirme" başlığında |
| Yer değiştirme grafiği | mm, işaretli, kanal başına. `stage_relative_x` farklı bir referansa göre ölçüldüğü için kesikli çizilir. Geçersiz örnekler boşluk olarak kalır. Her kanal onay kutusuyla gizlenebilir |
| İvme grafiği | m/s², sadece tanımlı sensörler: BASE, STAGE ("stage / floor 1" katmanı), FLOOR_2 ve FLOOR_3 (çatı); M2 ile anlaşılan adlar |
| Mock girdileri | sinüs, iki ton, frekans taraması, rastgele sarsıntı ve üç gerçek deprem kaydı (İzmit 1999, Kahramanmaraş 2023, İstanbul 2025); en büyük yer değiştirmeleri seçilen genliğe eşit olacak şekilde ölçeklenir |
| Replay | herhangi bir JSONL/NDJSON kaydı; panel `test-data/` (M3'ün beş kamera test çıktısı, M2'nin IMU kaydı) ve `examples/` klasörlerini listeler, dosya tek tıkla seçilir |
| Kaynak sağlığı | Her kaynak için bekliyor / canlı / eski / bağlantı yok durumu. Kabul edilen, reddedilen, tekrar eden ve geçersiz ölçüm sayaçları, akışın saat eşlemesi olup olmadığı |
| Verinin kaynağı | Üst çubukta `MOCK SIMULATION` / `REPLAY` etiketi her zaman görünür, OFF/ON karşılaştırmasında `SIMULATED` etiketi var. Oynatılan kayıt `recorded_origin` bilgisini korur |
| Kayıtlar (OFF ve ON) | **Create new record** (Live) bir OFF ve bir ON koşusunu `records/<isim>/off` ve `/on` altına kaydeder. **Load record** (her modda) iki koşudan birini oynatır. İki koşu sarsıntının başladığı anda hizalanır ve aynı uzunluğa kesilir, sonra kat kat karşılaştırılır (RMS, tepe, azalma); yanında iki koşunun base girdisi gösterilir. Girdiler farklıysa, girdi programları farklıysa ya da bildirilen stabilizatör durumu etiketle uyuşmuyorsa uyarı çıkar. Yeniden çekilen koşu silinmez, `_discarded/` içine taşınır. `records/example_mock` mock'tan üretilmiş, her yerde mock olarak işaretli bir örnek |
| Oynatma kontrolü | Mock ve replay t = 0'da duraklatılmış başlar (READY). Space oynatır/duraklatır, R aynı ayarlarla t = 0'a döner |
| Metrikler | Tepe \|x\| ve zaman ağırlıklı RMS. Boşlukları hesaba katan kapsama oranı ve kabul eşiği |
| OFF/ON karşılaştırması (mock) | Mock modda her kare aynı taban örneğinden stabilizör kapalı ve açık olarak hesaplanır ve canlı veriyle birlikte gelir. Akış durursa karşılaştırma da durur. Büyük çatı azalma yüzdesi, kat başına tablo, her kat için bir çizgisi olan "reduction over time" grafiği (her çizgi lejanttan gizlenebilir) ve kapalı formülden gelen kesikli "ideal reduction" çizgisi (yalnızca sinüs girdide), ayrıca "OFF vs ON details" kartında seçilen katman için OFF/ON grafiği. Bir kayıt yüklendiğinde bu bölüm onun yerine ölçülmüş iki koşuyu gösterir |
| Canlı bağlantılar | TCP üzerinden satır satır JSON, kopunca yeniden bağlanır. M3 okuyucusu hazır ve test edildi. M1 ve M2 bağlanabiliyor ama kayıtları yorumlanmadan saklanıyor. M2 okuyucusu (`adapters/imu.py`) yazıldı ve M2 dosyalarını oynatmak için kullanılıyor; canlı moda bilerek henüz bağlanmadı (bkz. `EXPECTATIONS.tr.md`, `INTEGRATION.md`) |

## Kamera + IMU birleştirme

Neden iki sensör birden: kamera (M3) konumu doğrudan ölçer ve kaymaz, ama saniyede
yaklaşık 30 kez ölçer, hızlı harekette bulanıklaşır ve marker göründüğü sürece çalışır.
IMU (M2) saniyede 100 kez ivme ölçer ve hiç görüşünü kaybetmez, ama ivmeden konuma
geçmek iki integral ister: v = ∫a dt, x = ∫v dt. Bu durumda sensördeki sabit bir b
sapması ½·b·t² olarak büyür; 0,02 m/s²'lik sapma 10 saniyede 1 metreye ulaşır. Her
sensör, ötekinin zayıf olduğu yerde güçlüdür.

Yöntem (`app/fusion.py`, gözlemci biçiminde yazılmış üçüncü dereceden tamamlayıcı
filtre), katman başına: BASE ↔ base_accel_x, FLOOR_1 ↔ stage_accel_x,
FLOOR_2 ↔ floor2_accel_x, FLOOR_3 ↔ roof_accel_x.

- Her IMU örneğinde: `v += (a − b̂)·dt`, `x += v·dt` (yamuk kuralı).
- Her kamera karesinde, hata `e = z − x` ile: `x += L1·e·dt`, `v += L2·e·dt`,
  `b̂ −= L3·e·dt`; burada `L1 = 3ωc`, `L2 = 3ωc²`, `L3 = ωc³` ve `ωc = 2π·0,5 Hz`.
  0,5 Hz'in altında kamera, üstünde IMU belirleyicidir; IMU'nun sabit sapması
  integrale girmek yerine öğrenilir (`b̂`).
- Kamera karesi gelmezse (kayıp ya da bulanık marker) IMU bir katmanı 1 saniye tek
  başına taşıyabilir; sonrasında birleşik değer tahminle doldurulmaz, "veri yok" olur.
- Yalnızca ortak deneme saatindeki örnekler birleştirilir. IMU saati eşlenmemişse
  birleştirme yapılmaz, ikiz kameraya döner.
- Karşılaştırma için IMU tek başına da, sınırlı kalsın diye 0,1 Hz sızıntıyla, iki kez
  integre edilir. Sapma varsa gerçek değerden `b / (2π·0,1)²` kadar uzağa oturur.

Birleşik ve integral değerleri türetilmiştir: canlı gösterilir, kaydedilen ham
örneklerden yeniden hesaplanır, denemeye ölçüm olarak yazılmaz ve tepe/RMS
metriklerine girmez. Mock'taki **realistic sensor errors** anahtarı sensör başına IMU
sapması (0,012, −0,008, 0,015, 0,02 m/s²), 0,01 m/s² IMU gürültüsü ve 0,05 mm kamera
gürültüsü ekler. S20 senaryosu sonucu doğrular: her katmanda birleşik değer kameraya
0,08 mm RMS içinde, tek başına IMU 20 mm ya da daha uzak, her sapma 0,002 m/s² içinde
öğrenilmiş ve 0,6 saniyelik çatı marker kaybı köprülenmiş.

## Gerçek deprem kayıtları (mock girdileri)

| Ad | Deprem | İstasyon, bileşen | Kaynak | Süre |
|---|---|---|---|---|
| `izmit1999` | 17 Ağu 1999 Kocaeli (İzmit), Mw 7.6 | İzmit (IZT), 90° | PEER NGA-West2, RSN1165 (işlenmiş yer değiştirme ve ivme) | 30 sn |
| `maras2023` | 6 Şub 2023 Kahramanmaraş (Pazarcık), Mw 7.8 | Kandilli KO.KHMN, Pazarcık, kuzey-güney | Kandilli Rasathanesi FDSN servisi, ham ivmeölçer sayımları | 99 sn |
| `istanbul2025` | 23 Nis 2025 İstanbul (Silivri açıkları), Mw 6.2 | Kandilli KO.SILV, Silivri, doğu-batı | Kandilli Rasathanesi FDSN servisi, ham ivmeölçer sayımları | 52 sn |

İki Kandilli kaydı `tools/import_kandilli_record.py` ile işlendi (sayımdan m/s²'ye,
0.1-25 Hz Butterworth filtre, her adımdan sonra yüksek geçiren filtreyle iki kez
integral, Arias şiddetinin %0.5-99 aralığına kırpma). `app/data/` içindeki her CSV
kaynağını yazan bir başlıkla başlar. İşlemeden sonra tepe yer ivmesi: Pazarcık
0.64 g, Silivri 0.056 g.

Mock simülasyonda her kayıt **en büyük yer değiştirmesi Amplitude'a eşit** olacak
şekilde ölçeklenir; ivme aynı katsayıyla ölçeklenir, zamanlama kaydın kendisidir. Bu
yüzden gerçek bir kayıt aynı genlikteki sinüsten daha yumuşak görünür: tepesi tek
kısa bir atımdır, kaydın çoğu onun çok altındadır ve yer değiştirmesine yavaş (birkaç
saniyelik) hareket hakimdir; bu da küçük ve rijit maketi neredeyse tek parça halinde
kaydırır. RMS değerleri bunu gösterir (10 mm'de İzmit: taban RMS 2.2 mm, 0.7 Hz
sinüste 7.1 mm).

## Bağımsız test

Ders her modülün kendi başına çalışmasını ve değerlendirilmesini istiyor. Digital Twin and Analytics bunu
yapabiliyor, çünkü denenmesi için sensör gerekmiyor. Doğru cevabı önceden bilinen bir
girdi yeterli.

`tools/run_verification.py` 19 senaryoyu ve bir OFF/ON çiftini, canlı panelin
kullandığı veri alma, normalize etme, saat eşleme, tamponlama, tekrar ayıklama ve
metrik kodunun aynısından geçirir. Sonra her sonucu çalıştırmadan önce yazılmış
beklentiyle karşılaştırır. Tepe veya RMS değeri formülle bilinen dalgalarda beklenti
matematiksel değerin kendisidir. Yani geçen bir kontrol, hesabın kendisiyle değil
matematikle uyuştuğunu gösterir.

| Girdi | Formül | Neyi sınar |
|---|---|---|
| hareket yok (0 mm) | tepe 0, RMS 0 | geçerli bir sıfır ölçümdür, eksik veri değildir |
| sabit kayma | tepe \|c\|, RMS \|c\| | en basit anlamlı durum |
| sinüs | tepe A, RMS A/√2 | referans durum |
| kare dalga | tepe A, RMS A | sert yön değişimleri, üretilen IMU kanalını doyurur |
| üçgen, testere dişi | tepe A, RMS A/√3 | parçalı doğrusal içerik |
| iki ton | RMS √((A₁²+A₂²)/2) | üst üste binme |
| frekans taraması | tepe A | bir bant boyunca davranış, örnek kaybı yok |
| basamak | tepe A, RMS A√((T−t₀)/T) | ani değişimlerin işlenmesi |
| kısa darbe | tepe A, RMS A√(w/T) | büyük tepe, küçük RMS |
| belirlenimci gürültü | — | farklı çalıştırmalarda aynı sonuç |

Formülle bilinen bu sinyaller yalnızca bu doğrulama için var. Dashboard ve komut satırı
sinüs, iki ton, frekans taraması, rastgele sarsıntı ve üç gerçek deprem kaydı (İzmit
1999, Kahramanmaraş 2023, İstanbul 2025) sunar.

Arızalar dalgadan bağımsız verilir, yani her girdi her arızayla çalıştırılabilir: çatı
markerının kaybı, kamera referansının kaybı, IMU verisinin kesilmesi, IMU'nun doyması,
tekrar eden kareler, sırası karışmış kareler ve onaylı saat eşlemesi olmayan bir akış.
Her birinin sadece beklenen bir sayısı değil, beklenen bir davranışı da var.

Rapor `verification/verification-report.md` ve `.html` olarak yazılır. İçinde her
kontrol için beklenen ve ölçülen değer tablosu, kullanılan formüller ve doğrulama
planının dürüst bir kapsama haritası var: paket hangi maddeleri kapatıyor, hangileri
kısmi kalıyor, hangileri gerçek kaynaklar bağlanana kadar cevaplanamıyor.

## Klasör yapısı

```text
M4-digital-twin/
  app/
    __main__.py          komut satırı girişi (python3 -m app)
    config.py            F01 ayarların doğrulanması
    waveforms.py         mock taban girdileri (gerçek deprem kayıtları dahil) ve
                         formülle bilinen doğrulama sinyalleri
    data/                üç deprem kaydı, yer değiştirme/ivme CSV'si olarak işlenmiş
    faults.py            dalgadan bağımsız verilebilen arızalar
    fusion.py            katman başına kamera + IMU birleştirme (tamamlayıcı filtre)
    scenarios.py         bağımsız test paketi ve beklentileri
    model.py             F05/F06 normalize Sample ve Event tipleri
    clockmap.py          F07 kaynak saati -> deneme zamanı
    health.py            F08 akış sağlığı durumları
    buffers.py           F09 sınırlı kanal tamponları ve tekrar ayıklama
    metrics.py           F15 tepe, zaman ağırlıklı RMS, kapsama
    compare.py           F16 OFF/ON karşılaştırması ve uyarılar
    recorder.py          F13/F14/F17/F18 tek bir koşunun kaydı ve dışa aktarma
    records.py           OFF/ON kayıtları: klasörler, hizalama, kesme, karşılaştırma
    pipeline.py          F03/F04/F10/F19 veri alma akışının yönetimi
    server.py            yerel HTTP ve Server-Sent Events
    pacing.py            duraklatılabilen oynatma saati (Space)
    ab.py                OFF/ON formül tahmini ve senaryolu A/B koşusu
    transport.py         canlı kaynaklar için TCP üzerinden JSON istemcisi
    adapters/            base, cv (M3 kayıtları), imu (M2 kayıtları), synthetic, replay, live
    web/                 index.html, app.js, style.css
  contracts/
    normalized-sample.schema.json   iç örnek formatı (değişmedi)
    event.schema.json               iç olay kaydı (yeni)
  examples/              sentetik örnek kayıtlar (değişmedi)
  test-data/             diğer modüllerin gerçek test çıktıları, Replay'de sunulur
    m3/                  M3'ün beş kamera koşusu (M3-computer-vision/results kopyaları)
    m2/                  M2'nin IMU kaydı
  records/               OFF/ON kayıtları; git'te sadece example_mock paylaşılır
  screenshots/           sunum için panel ekran görüntüleri, açıklamalarıyla
  tools/
    replay.py            eski replay aracı (değişmedi)
    make_fixture.py      daha uzun sentetik kayıt üretici
    run_verification.py  test paketini çalıştırıp kabul raporunu yazar
    make_example_record.py  records/example_mock kaydını yeniden üretir
    import_kandilli_record.py  Kandilli ivmeölçer kaydını dalga CSV'sine çevirir (obspy gerekir)
  tests/                 165 test, sadece standart kütüphane
  EXPECTATIONS.md, .tr.md  M1-M3'ten beklentiler ve koordinasyon planı
  INTEGRATION.md         varsayımlar, açık kararlar, doğrulama durumu
  USAGE.md, USAGE.tr.md  panelin kullanımı (İngilizce, Türkçe)
  TODO.md, TODO.tr.md    eksikler ve diğer modüllerden beklenenler
  README.tr.md           bu dosya
```

## Uygulama tercihleri ve nedenleri

- **Sadece standart kütüphane, derleme adımı yok.** Planlama paketi React + Vite +
  Recharts ve FastAPI önermişti. Bu yığın da olurdu, ama sunum bilgisayarında
  `npm install` ve `pip install` gerektirir. Son tarih yaklaşırken internetsiz bir
  demoda bu gerçek bir risk. Bu yüzden panel tek bir sabit sayfa ve standart
  kütüphaneyle yazılmış bir HTTP sunucusundan oluşuyor. Veri formatları ve sözleşme
  değişmedi, yani ileride arayüz React + Recharts'a geçirilirse sadece `app/web/`
  değişir.
- **WebSocket yerine Server-Sent Events.** Veri sunucudan itilir, sorgulama yok, ve
  standart kütüphane bunu sunabiliyor. Taşıma `server.py` içinde ayrı tutuldu.
  WebSocket ya da TCP tabanlı bir taşıma aynı veriyi kullanabilir.
- **Mock veri de gerçek yoldan geçiyor.** Sentetik üretici, M3'ün önerdiği ölçüm
  kaydı biçiminde ve örnek M1/M2 kayıtları biçiminde veri üretiyor. Bu veri canlı
  bir bağlantının kullanacağı doğrulama, normalize etme, saat eşleme, tamponlama ve
  kayıt kodunun aynısından geçiyor. Mock veri için arayüze giden ayrı bir kestirme yol
  yok.

## Kodun uyguladığı dürüstlük kuralları

Bunlar sadece yazılmış değil, testlerle kontrol ediliyor:

- Eksik veya geçersiz bir okuma `null` ve `valid=false` olur. Asla sıfır olmaz, son
  bilinen değer şimdiki değer gibi gösterilmez, grafikte nokta olarak çizilmez.
- Geçerli bir `0.0` ölçümdür ve eksik veriden ayrı tutulur.
- Kamera referansı kaybolursa sadece kapanan marker değil, bütün kamera
  yer değiştirmeleri geçersiz sayılır.
- Saat eşlemesi olmayan bir akış `trial_t_ms=null`, `clock_map_id=null`,
  `synchronized=false` taşır ve kaynaklar arası analize giremez.
- Oynatılan sentetik bir kayıt `recorded_origin=synthetic` bilgisini korur, yani
  asla ölçülmüş veri gibi gösterilemez.
- Aynı `(source, trial_id, sequence, channel)` bir kez sayılır. Geç gelen bir örnek
  canlı görünümü geri sarmaz.
- Kapsama eşiğin altına düşerse ya da uygun bir örnek çifti yoksa RMS hesaplanmaz.
  Zayıf bir değer ya da NaN gösterilmez.
- OFF metriği sıfırsa veya anlaşılan gürültü eşiğinin altındaysa `reduction_pct`
  hesaplanmaz. Negatif bir değer (kontrol açıkken daha kötü) olduğu gibi gösterilir.
- `UNKNOWN` kontrol durumu asla `OFF` sayılmaz.
- Kayıt sırasında bir hata olursa deneme eksik olarak işaretlenir ve görüntü devam
  etse bile operatör bunu görür.

## Planlama paketi

- [Yazılım tasarımı](../docs/Digital%20Twin%20%26%20Analytics/Module4_Software_Design.md)
- [Girdi/çıktı ve mimari diyagramlar](../docs/Digital%20Twin%20%26%20Analytics/Architecture.md)
- [Veri arayüzleri ve açık entegrasyon kararları](../docs/Digital%20Twin%20%26%20Analytics/Data_Interfaces.md)
- [Bağımsız doğrulama planı](../docs/Digital%20Twin%20%26%20Analytics/Verification_Plan.md)
- [İç örnek şeması](contracts/normalized-sample.schema.json)
- [Sentetik kayıtlar](examples/README.md)

## Girdiler ve çıktılar

| Kaynak | Girdi | Kullanım |
|---|---|---|
| M1 | Stabilizör konumu, zaman damgası, ON/OFF ve limit/arıza durumu | Stabilizör görünümü, kontrol durumu etiketleri, denemelerin ayrılması |
| M2 | BASE, STAGE, FLOOR_2 ve FLOOR_3'ten m/s² cinsinden X ivmesi, zaman damgası, sensör sağlığı | İvme grafikleri, tepe/RMS metrikleri ve kamerayla birleştirilen katman konumu |
| M3 | BASE ve FLOOR_1-3 için mm cinsinden işaretli X yer değiştirmesi (FLOOR_1 = "stage / floor 1" katmanı), zaman damgası, geçerlilik/güven ve olaylar | Ölçülen yapı hareketi ve yer değiştirme grafikleri |
| Yerel örnekler | Açıkça sentetik kayıtlar veya kaydedilmiş denemeler | Bağımsız geliştirme ve replay |

Çıktılar: canlı yapı görünümü, eşlenmiş grafikler, akış kalitesi göstergeleri, deneme
başına tepe/RMS metrikleri, OFF/ON karşılaştırması, dışa aktarılan veri ve rapor
dosyaları.

## Sıradaki adımlar

1. M1-M3 ile saat eşleme, +X yönü ve taşıma konusunda anlaşmak (bkz.
   `EXPECTATIONS.tr.md`). Sonra M2 okuyucusunu canlı moda bağlamak ve M1 okuyucusunu
   `app/adapters/base.py` üzerine yazmak. M1'in sarsıntı başladı/bitti olayları ve program bilgisi, bugün
   OFF ve ON koşularını hizalamak için kullanılan başlangıç tespitinin yerini alacak.
2. Sunum bilgisayarında uzun süreli tampon ve gecikme ölçümü (V19).
3. Kaydedilmiş fiziksel bir deneme olduğunda replay eşdeğerliği (V20).

2. ve 3. maddeler bağımsız test paketinin ulaşamadığı tek doğrulama planı maddeleri,
çünkü ikisi de bir üretici değil gerçek bir kaynak gerektiriyor.

Kapsam sınırı değişmedi: Digital Twin and Analytics gecikmeye duyarlı motor döngüsünü asla çalıştırmaz.
Kamera, sunucu ve panel bağlı değilken Modül 1 kendi başına çalışabilmelidir.
