# Catatan Diskusi — Aplikasi Text-to-Speech
_Terakhir diperbarui: 10 Desember 2026_

## Permintaan
- Buat UI + kode aplikasi text-to-speech
- Dropdown pilih bahasa (Bahasa Indonesia)
- Suara stabil hingga akhir
- Karakter suara pria & wanita
- Tipe suara sesuai jenis kelamin
- Pilihan emosi/vibe: ceria, sedih, puitis (dll.)
- Kolom narasi tanpa batas karakter
- Tombol unduh output MP3 ke penyimpanan internal

## Keputusan teknis
- Backend: Python Flask; mesin suara: `edge-tts` (gratis, suara neural)
- Suara ID: `id-ID-ArdiNeural` (pria), `id-ID-GadisNeural` (wanita); juga Jawa, Sunda, English
- Tipe suara pria: Bariton, Normal, Tenor, Bapak/Dewasa, Remaja Pria
- Tipe suara wanita: Alto, Normal, Sopran, Ibu/Dewasa, Remaja Putri
- Emosi: Netral, Ceria, Sedih, Puitis, Semangat, Tenang, Serius/Berita, Misterius
  - dibuat lewat pengaturan nada (Hz), tempo (%), volume (%) — bukan mode emosi bawaan
- Stabil: teks dipecah per kalimat ≤1.500 karakter, parameter sama untuk semua bagian,
  digabung jadi satu MP3; retry otomatis 3x
- Progres ditampilkan per bagian (penting untuk teks panjang)
- Unduh: Android → folder Download (penyimpanan internal); komputer → pilih folder (showSaveFilePicker)
- Tombol Bagikan (Web Share API)

## Status
- ✅ Kode selesai: `app.py`, `templates/index.html`, `requirements.txt`, `README.md`
- ✅ Diuji dengan mesin suara tiruan: 61.000 karakter → 42 bagian → 1 MP3 valid, unduhan berfungsi
- ⚠️ Suara asli belum bisa diuji di ruang kerja Claude (layanan suara diblokir di sana);
  perlu dicoba di perangkat sendiri dengan internet

## Ide lanjutan (belum dikerjakan)
- Jadikan APK Android (mis. pakai Kivy/BeeWare atau WebView)
- Mode offline (mesin TTS lokal)
- Tambah jeda/penekanan khusus via tanda baca atau tag
