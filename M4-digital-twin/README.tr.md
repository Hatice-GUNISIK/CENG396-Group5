# Digital Twin and Analytics

English: [README.md](README.md)

**Sorumlular:** Semih Çakır ve Enes Taha Kılıç
**Durum (3 Aralık 2026):** Üç modlu, çalışan yerel panel: mock simülasyon, replay ve
canlı. Canlı mod bugün Modül 3'ü okuyabiliyor. Modül 1 ve Modül 2'nin formatları
henüz belli değil. Aynı sarsıntıyla yapılmış iki koşudan oluşan OFF/ON kayıtları
alınabiliyor, oynatılabiliyor ve karşılaştırılabiliyor. Hiçbir yerde fiziksel ölçüm
yapıldığı iddia edilmiyor.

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
python3 -m app --waveform square --frequency 0.4   # farklı bir test girdisi
python3 -m app --waveform chirp --fault marker-loss --fault imu-dropout
python3 -m app --replay examples/cv_mock.jsonl     # M3 formatındaki örneği oynat
python3 -m app --replay examples/normalized_mock.jsonl --speed 0.5
python3 -m app --port 9000 --records-root ~/strata-records --verbose
python3 -m app --autostart                          # Space beklemeden hemen başla
python3 -m app --config my-config.json
python3 -m app --live --m3 127.0.0.1:5003           # gerçek kamera akışını oku
```

Dalga şekli, genlik, frekans, mock kontrolcünün kazancı ve gecikmesi ve altı arıza,
panel çalışırken arayüzden de değiştirilebilir. Simülasyon Space'e (ya da ▶'ye)
basılana kadar t = 0'da bekler. Sonra Space duraklatır ve devam ettirir, R (ya da ↺)
t = 0'a döner, F sunum modunu açıp kapatır.

Bağımsız test paketini çalıştırıp kabul raporunu yazmak için:

```sh
python3 tools/run_verification.py                    # 18 senaryo ve OFF/ON çifti
python3 tools/run_verification.py --list             # her senaryo ne yapıyor
python3 tools/run_verification.py --scenario S11 --verbose
python3 tools/run_verification.py --out ~/strata-trials/verification --json
```

Birim testleri:

```sh
python3 -m unittest discover -s tests -t . -v        # 156 test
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
| Ölçüme dayalı 2B önden görünüm | Sabit masa, taban, türetilmiş stabilizör konumu (`xs = xb + xr`), M3 kanallarından kat 1-3. Verisi olmayan hedef kesikli çizilir ve etiketlenir, tahminle doldurulmaz |
| Yer değiştirme grafiği | mm, işaretli, kanal başına. `stage_relative_x` farklı bir referansa göre ölçüldüğü için kesikli çizilir. Geçersiz örnekler boşluk olarak kalır. Her kanal onay kutusuyla gizlenebilir |
| İvme grafiği | m/s², sadece tanımlı sensörler |
| Kaynak sağlığı | Her kaynak için bekliyor / canlı / eski / bağlantı yok durumu. Kabul edilen, reddedilen, tekrar eden ve geçersiz ölçüm sayaçları, akışın saat eşlemesi olup olmadığı |
| Verinin kaynağı | Üst çubukta `MOCK SIMULATION` / `REPLAY` etiketi her zaman görünür, OFF/ON karşılaştırmasında `SIMULATED` etiketi var. Oynatılan kayıt `recorded_origin` bilgisini korur |
| Kayıtlar (OFF ve ON) | **Create new record** (Live) bir OFF ve bir ON koşusunu `records/<isim>/off` ve `/on` altına kaydeder. **Load record** (her modda) iki koşudan birini oynatır. İki koşu sarsıntının başladığı anda hizalanır ve aynı uzunluğa kesilir, sonra kat kat karşılaştırılır (RMS, tepe, azalma); yanında iki koşunun base girdisi gösterilir. Girdiler farklıysa, girdi programları farklıysa ya da bildirilen stabilizatör durumu etiketle uyuşmuyorsa uyarı çıkar. Yeniden çekilen koşu silinmez, `_discarded/` içine taşınır. `records/example_mock` mock'tan üretilmiş, her yerde mock olarak işaretli bir örnek |
| Oynatma kontrolü | Mock ve replay t = 0'da duraklatılmış başlar (READY). Space oynatır/duraklatır, R aynı ayarlarla t = 0'a döner |
| Metrikler | Tepe \|x\| ve zaman ağırlıklı RMS. Boşlukları hesaba katan kapsama oranı ve kabul eşiği |
| OFF/ON karşılaştırması (mock) | Mock modda her kare aynı taban örneğinden stabilizör kapalı ve açık olarak hesaplanır ve canlı veriyle birlikte gelir. Akış durursa karşılaştırma da durur. Kat başına kayan pencere ve koşu boyu azalma gösterilir, formül tahmini "formül" diye etiketlenir. Bir kayıt yüklendiğinde bu bölüm onun yerine ölçülmüş iki koşuyu gösterir |
| Canlı bağlantılar | TCP üzerinden satır satır JSON, kopunca yeniden bağlanır. M3 okuyucusu hazır ve test edildi. M1 ve M2 bağlanabiliyor ama formatları belli olana kadar kayıtları yorumlanmadan saklanıyor (bkz. `EXPECTATIONS.tr.md`, `INTEGRATION.md`) |

## Bağımsız test

Ders her modülün kendi başına çalışmasını ve değerlendirilmesini istiyor. Digital Twin and Analytics bunu
yapabiliyor, çünkü denenmesi için sensör gerekmiyor. Doğru cevabı önceden bilinen bir
girdi yeterli.

`tools/run_verification.py` 18 senaryoyu ve bir OFF/ON çiftini, canlı panelin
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
    waveforms.py         tepe/RMS değeri formülle bilinen test girdileri
    faults.py            dalgadan bağımsız verilebilen arızalar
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
    adapters/            base, cv (M3 kayıtları), synthetic, replay, live
    web/                 index.html, app.js, style.css
  contracts/
    normalized-sample.schema.json   iç örnek formatı (değişmedi)
    event.schema.json               iç olay kaydı (yeni)
  examples/              sentetik örnek kayıtlar (değişmedi)
  records/               OFF/ON kayıtları; git'te sadece example_mock paylaşılır
  tools/
    replay.py            eski replay aracı (değişmedi)
    make_fixture.py      daha uzun sentetik kayıt üretici
    run_verification.py  test paketini çalıştırıp kabul raporunu yazar
    make_example_record.py  records/example_mock kaydını yeniden üretir
  tests/                 156 test, sadece standart kütüphane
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
| M2 | Kalibre edilmiş ivme, zaman damgası, sensör kimliği ve sağlığı | İvme grafikleri ve tepe/RMS metrikleri |
| M3 | BASE ve FLOOR_1-3 için mm cinsinden işaretli X yer değiştirmesi, zaman damgası, geçerlilik/güven ve olaylar | Ölçülen yapı hareketi ve yer değiştirme grafikleri |
| Yerel örnekler | Açıkça sentetik kayıtlar veya kaydedilmiş denemeler | Bağımsız geliştirme ve replay |

Çıktılar: canlı yapı görünümü, eşlenmiş grafikler, akış kalitesi göstergeleri, deneme
başına tepe/RMS metrikleri, OFF/ON karşılaştırması, dışa aktarılan veri ve rapor
dosyaları.

## Sıradaki adımlar

1. M1-M3 ile saat eşleme, sensör yerleşimi, birimler ve taşıma konusunda anlaşmak
   (bkz. `EXPECTATIONS.tr.md`), sonra M1 ve M2 okuyucularını `app/adapters/base.py`
   üzerine yazmak. M1'in sarsıntı başladı/bitti olayları ve program bilgisi, bugün
   OFF ve ON koşularını hizalamak için kullanılan başlangıç tespitinin yerini alacak.
2. Sunum bilgisayarında uzun süreli tampon ve gecikme ölçümü (V19).
3. Kaydedilmiş fiziksel bir deneme olduğunda replay eşdeğerliği (V20).

2. ve 3. maddeler bağımsız test paketinin ulaşamadığı tek doğrulama planı maddeleri,
çünkü ikisi de bir üretici değil gerçek bir kaynak gerektiriyor.

Kapsam sınırı değişmedi: Digital Twin and Analytics gecikmeye duyarlı motor döngüsünü asla çalıştırmaz.
Kamera, sunucu ve panel bağlı değilken Modül 1 kendi başına çalışabilmelidir.
