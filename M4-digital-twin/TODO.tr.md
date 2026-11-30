# Digital Twin and Analytics - yapılacaklar listesi

English: [TODO.md](TODO.md)

Son güncelleme: 30 Kasım 2026. Demo 4 Aralık, final 30 Aralık.

Mock simülasyon ve replay çalışıyor, testleri geçiyor. Eksiklerin çoğu gerçek veriyle
ilgili ve diğer modüllerden gelecek bilgiye bağlı.

## Diğer modüllerden beklediklerimiz

### M1 (stabilizör ve kontrol)

- [ ] Gönderdikleri verinin formatı: alan adları, birimler, durum kodları
- [ ] Sahnenin tabana göre konumu (mm) ve zaman damgası
- [ ] Kontrolün açık mı kapalı mı olduğu
- [ ] Limit ve arıza uyarıları (sınıra dayandı, motor hatası vb.)
- [ ] Hangi port ve bağlantı türü (TCP mi, seri port mu)
- [ ] Sahnenin mutlak konumunu M1 mi verecek, yoksa kamera mı işaretleyecek? Grupça
      karar verilmeli.

Bunlar gelene kadar canlı modda kontrol durumu "UNKNOWN" görünür.

### M2 (IMU sensörleri)

- [ ] `contracts/M2_IMU_DIRECTIVE.md` dosyası M2'ye gönderildi mi? Cevabı alındı mı?
- [ ] Dört sensörün yeri. Önerimiz taban, stabilizör, kat 1 ve çatı.
- [ ] Örnekleme hızı (en az 100 Hz), ölçüm aralığı, kullanılan filtre
- [ ] +X yönünün donanımda kontrol edilmesi. Dört sensör de aynı yöne bakmalı.
- [ ] Yerçekiminin çıkarılıp çıkarılmadığı
- [ ] Port (önerimiz 5002)
- [ ] 30 saniyelik örnek kayıt dosyası

### M3 (kamera)

- [ ] M3'ün PDF'indeki format kesinleşti mi? Bizim okuyucu o formata göre yazıldı ve
      test edildi.
- [ ] "reference_lost" durumunda bütün değerlerin geçersiz sayılması doğru mu?
- [ ] Sıfır noktası nasıl alınıyor? Deneme başında mı, sabit bir referansa göre mi?
- [ ] Kare hızı ve gecikme
- [ ] Port (şu an 5003 varsayılıyor)
- [ ] Gerçek kameradan alınmış kısa bir kayıt dosyası

### Bütün grup

- [ ] Saatlerin nasıl eşleneceği. Seçenekler: hepsi aynı bilgisayarda çalışır, deneme
      başında tabana bir darbe vurulur ya da ping ile saat sorulur.
- [ ] +X yönünün herkes için aynı fiziksel yön olması
- [ ] Bağlantı yöntemi. Şu an TCP üzerinden satır satır JSON varsayılıyor (M3'ün önerisi).

## Bizim tarafta yapılacaklar

Demodan önce (4 Aralık):

- [ ] Demo akışını sunum bilgisayarında baştan sona prova et
- [ ] Panelin ekran kaydını al
- [ ] Doğrulama raporunu yeniden üret ve kontrol et
- [ ] Enes'le birlikte paneli gözden geçir

Veri formatları gelince:

- [ ] M2 okuyucusunu yaz (dört sensör, `M2_IMU_DIRECTIVE.md` formatı)
- [ ] M1 okuyucusunu yaz
- [x] Mock simülasyonda her katmanda bir ivme kanalı var (taban, stage, kat 1-3),
      her biri kendi katmanının renginde
- [ ] Canlı ivme kanallarını M2'nin gerçekten taktığı sensörlere göre ayarla
- [ ] Karşılaştırmaya iki oran ekle: stage ÷ base (stabilizörün etkisi) ve çatı ÷ stage
      (yapının tepkisi)
- [ ] Saat eşleme için darbe tespiti veya ping desteği
- [ ] Gerçek kayıtlarla 250 ms boşluk ve yüzde 60 kapsama eşiklerini yeniden ayarla.
      Şu anki değerler tahmin.

Finale kadar (30 Aralık):

- [ ] Gerçek donanımla OFF ve ON denemeleri kaydet, karşılaştır
- [ ] Ölçülen gecikme ve kare hızını rapora ekle (şu an ölçülmedi)
- [ ] Doğrulama planında "kısmi" veya "yapılamadı" kalan maddeleri kapat
- [ ] `INTEGRATION.md` dosyasını son duruma göre güncelle

## Bilinen eksikler

- Canlı modda OFF ve ON aynı anda gösterilemiyor. Gerçek sistemde iki ayrı deneme
  kaydedilip karşılaştırılmalı. Taban hareketi iki denemede aynı olmayacağı için
  oran (çatı ÷ taban) kullanılmalı.
- Gecikme, titreşim ve gerçek örnekleme hızı hiç ölçülmedi, çünkü henüz gerçek kaynak
  bağlı değil.
- Mock modda stabilizör sadece kazanç ve gecikmeden oluşan basit bir model. Gerçek
  motorun davranışını temsil etmez.
