# Digital Twin and Analytics - yapılacaklar listesi

English: [TODO.md](TODO.md)

Son güncelleme: 3 Aralık 2026. Demo 4 Aralık, final 30 Aralık.

Mock simülasyon, replay ve OFF/ON kayıtları çalışıyor, testleri geçiyor. Eksiklerin
çoğu gerçek veriyle ilgili ve diğer modüllere bağlı. Her modülden ne beklediğimiz
ve nasıl koordine olmayı planladığımız [EXPECTATIONS.tr.md](EXPECTATIONS.tr.md)
dosyasında; açık sorular burada kısaca tekrar ediliyor.

## Diğer modüllerden beklediklerimiz

### M1 (stabilizatör ve sarsıntı)

- [ ] Durum kaydı formatı: stabilizatör durumu, stage konumu, sınır ve arıza bayrakları
- [ ] Sarsıntı programı: OFF ve ON koşuları için aynı program tekrarlanabiliyor mu?
- [ ] Program bilgisiyle birlikte `shake_started` / `shake_stopped` olayları
- [ ] Stage'in mutlak konumu kimde: M1 mi, kamera mı?
- [ ] Port (5001 önerildi) ve 30 saniyelik örnek dosya
- [ ] M1'in mevcut çalışmasını kendi klasörüne pushlaması, ortak format için inceleyeceğiz

Bunlar gelene kadar live modda stabilizatör "UNKNOWN", bir koşunun girdisi de
"set by Module 1, not reported" olarak görünür.

### M2 (IMU sensörleri)

- [ ] `EXPECTATIONS.tr.md` bölüm 3'ün M2'ye iletilmesi ve cevabı
- [ ] Sensörler base, stage, kat 1 ve çatıda; +X donanımda kontrol edildi mi
- [ ] Örnekleme hızı (en az 100 Hz), ölçüm aralığı ve filtre
- [ ] Port (5002 önerildi) ve bir senkron vuruşu içeren 30 saniyelik örnek dosya

### M3 (kamera)

- [ ] M3'ün öneri dokümanındaki format kesin mi? Okuyucumuz ona göre yazıldı ve test edildi.
- [ ] "reference_lost" geldiğinde bütün değerlerin geçersiz sayılması doğru mu?
- [ ] Sıfır noktası nasıl alınıyor: her deneme başında mı, sabit bir referansa göre mi?
- [ ] Kare hızı ve gecikme, port (5003 varsayıldı), gerçek kameradan kısa bir kayıt

### Bütün grup

- [ ] Saatlerin eşlenmesi: aynı bilgisayar, senkron vuruşu ya da saat sorgusu
- [ ] +X herkes için aynı fiziksel yön
- [ ] Demo laptopunda portlar ve adresler

## Bizim tarafta yapılacaklar

30 Kasım'dan beri yapılanlar:

- [x] Simülasyon açılışta Space'i bekliyor; R t = 0'a döndürüyor
- [x] Mock ekranı sadeleşti (mock'ta kayıt kontrolleri ve durum rozetleri yok)
- [x] OFF/ON kayıtları: kayıt açma, OFF ve ON koşularını kaydetme, yükleme, oynatma, karşılaştırma
- [x] Koşular sarsıntının başladığı anda hizalanıyor ve aynı uzunluğa kesiliyor
- [x] Her koşunun girdi dalgası saklanıyor; OFF ve ON girdileri farklıysa uyarı
- [x] `records/example_mock` örnek mock kaydı
- [x] Bütün modüller için tek bir beklenti dokümanı (`EXPECTATIONS.md`)

Demodan önce (4 Aralık):

- [ ] Demo akışını sunum bilgisayarında baştan sona prova et
- [ ] Demo laptopunda projeyi iCloud'a bağlı Masaüstü klasöründen çıkar (iCloud
      dosyaları buluta taşıyor ve sunucu yavaş açılıyor)
- [ ] Doğrulama raporunu yeniden üret ve kontrol et
- [ ] Enes'le birlikte paneli gözden geçir

Veri formatları gelince:

- [ ] M2 okuyucusunu yaz
- [ ] M1 okuyucusunu yaz; OFF ve ON koşularını hizalamak için base sinyalinden
      başlangıç tespiti yerine M1'in sarsıntı başladı/bitti olaylarını kullan
- [ ] Canlı ivme kanallarını M2'nin gerçekten taktığı sensörlere göre ayarla
- [ ] Karşılaştırmaya iki oran ekle: stage ÷ base (stabilizatörün etkisi) ve çatı ÷ stage
      (yapının tepkisi)
- [ ] Saat eşleme için darbe tespiti ya da saat sorgusu
- [ ] Gerçek kayıtlarla 250 ms boşluk, %60 kapsama ve %25 girdi uyumu eşiklerini
      yeniden ayarla. Şu anki değerler tahmin.

Finale kadar (30 Aralık):

- [ ] Gerçek donanımla OFF ve ON koşuları kaydet, karşılaştır
- [ ] Ölçülen gecikme ve kare hızını rapora ekle (şu an ölçülmedi)
- [ ] Doğrulama planında "kısmi" veya "yapılamadı" kalan maddeleri kapat
- [ ] `INTEGRATION.md` dosyasını son duruma göre güncelle

## Bilinen eksikler

- Gerçek sistemde OFF ve ON iki ayrı koşu. Sarsıntı hiçbir zaman birebir aynı
  olmaz, bu yüzden sonucun yanında iki koşunun base girdisi de her zaman gösteriliyor.
- Sarsıntının başlangıcı base sinyalinden tespit ediliyor (en büyük sapmanın %15'ini
  geçen ilk hareket). M1'in başladı/bitti olayları gelince bunun yerini alacak.
- Gecikme, titreşim ve gerçek örnekleme hızı hiç ölçülmedi, çünkü henüz gerçek kaynak
  bağlı değil.
- Mock modda stabilizatör sadece kazanç ve gecikmeden oluşan basit bir model. Gerçek
  motorun davranışını temsil etmez.
