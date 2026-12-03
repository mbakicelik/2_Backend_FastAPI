using System;
using System.Linq;
using System.Threading.Tasks;
using Microsoft.Maui.ApplicationModel;
using Microsoft.Maui.Controls;
using Microsoft.Maui.Controls.Shapes;
using Microsoft.Maui.Graphics;
using ZXing.Net.Maui;
using ZXing.Net.Maui.Controls;

namespace SmartWarehouse.Client.Views;

public enum BarcodeScanMode
{
    Ean13,
    QrCode,
    Both,
    ProductLabel
}

/// <summary>
/// EAN-13 (yatay dar şerit + lazer çizgisi) veya QR (kare köşe çerçevesi) için
/// kamera önizlemesinin üstüne çizilen minimal kılavuz katmanı.
/// </summary>
public class BarcodeScannerGuideDrawable : IDrawable
{
    public BarcodeScanMode Mode { get; set; } = BarcodeScanMode.Ean13;

    public void Draw(ICanvas canvas, RectF dirtyRect)
    {
        canvas.SaveState();

        float w = dirtyRect.Width;
        float h = dirtyRect.Height;
        float pad = 12f;
        float corner = Math.Min(26f, Math.Min(w, h) * 0.25f);

        canvas.StrokeColor = Mode == BarcodeScanMode.QrCode
            ? Color.FromArgb("#10B981")
            : Color.FromArgb("#38BDF8");
        canvas.StrokeSize = 3.5f;
        canvas.StrokeLineCap = LineCap.Round;

        // Sol-üst köşe
        canvas.DrawLine(pad, pad + corner, pad, pad);
        canvas.DrawLine(pad, pad, pad + corner, pad);
        // Sağ-üst köşe
        canvas.DrawLine(w - pad - corner, pad, w - pad, pad);
        canvas.DrawLine(w - pad, pad, w - pad, pad + corner);
        // Sol-alt köşe
        canvas.DrawLine(pad, h - pad - corner, pad, h - pad);
        canvas.DrawLine(pad, h - pad, pad + corner, h - pad);
        // Sağ-alt köşe
        canvas.DrawLine(w - pad - corner, h - pad, w - pad, h - pad);
        canvas.DrawLine(w - pad, h - pad - corner, w - pad, h - pad);

        // EAN-13 modunda ortada yatay tarama lazeri
        if (Mode != BarcodeScanMode.QrCode)
        {
            float midY = h * 0.5f;
            canvas.StrokeColor = Color.FromArgb("#EF4444");
            canvas.StrokeSize = 2f;
            canvas.DrawLine(pad + 6f, midY, w - pad - 6f, midY);
        }

        canvas.RestoreState();
    }
}

/// <summary>
/// P1-4 + UX V2: Dış kamera uygulamasını açmadan, taranacak kod tipine özel boyutlandırılmış
/// (QR için 250x250 kare, EAN-13 için yatay 145px barkod şeridi) otomatik algılayan canlı tarayıcı.
/// </summary>
public class LiveBarcodeScannerPage : ContentPage
{
    private readonly CameraBarcodeReaderView _reader;
    private readonly TaskCompletionSource<string?> _tcs = new();
    private bool _handled;

    public LiveBarcodeScannerPage(string title = "Canlı Barkod / QR Tarayıcı", BarcodeScanMode mode = BarcodeScanMode.Both)
    {
        Title = title;
        BackgroundColor = Color.FromArgb("#F00B1120");

        var formats = mode switch
        {
            BarcodeScanMode.Ean13 => BarcodeFormat.Ean13,
            BarcodeScanMode.QrCode => BarcodeFormat.QrCode,
            BarcodeScanMode.ProductLabel => BarcodeFormat.Ean13 | BarcodeFormat.Ean8 | BarcodeFormat.UpcA | BarcodeFormat.Code128 | BarcodeFormat.Code39 | BarcodeFormat.QrCode,
            _ => BarcodeFormat.Ean13 | BarcodeFormat.QrCode
        };

        _reader = new CameraBarcodeReaderView
        {
            IsDetecting = true,
            HorizontalOptions = LayoutOptions.Fill,
            VerticalOptions = LayoutOptions.Fill,
            Options = new BarcodeReaderOptions
            {
                Formats = formats,
                AutoRotate = true,
                Multiple = false,
                TryHarder = true,
                TryInverted = true
            }
        };
        _reader.BarcodesDetected += OnBarcodesDetected;

        var guideOverlay = new GraphicsView
        {
            Drawable = new BarcodeScannerGuideDrawable { Mode = mode },
            InputTransparent = true,
            HorizontalOptions = LayoutOptions.Fill,
            VerticalOptions = LayoutOptions.Fill
        };

        // QR için tam kare (250x250), EAN-13 için barkod oranında yatay çerçeve (145 yükseklik)
        bool isQr = mode == BarcodeScanMode.QrCode;
        var previewFrame = new Border
        {
            WidthRequest = isQr ? 250 : 320,
            HeightRequest = isQr ? 250 : 145,
            HorizontalOptions = LayoutOptions.Center,
            Stroke = isQr ? UiComponents.Emerald : Color.FromArgb("#38BDF8"),
            StrokeThickness = 2,
            StrokeShape = new RoundRectangle { CornerRadius = isQr ? 20 : 14 },
            BackgroundColor = Colors.Black,
            Content = new Grid
            {
                Children = { _reader, guideOverlay }
            }
        };

        var badgeText = mode switch
        {
            BarcodeScanMode.Ean13 => "EAN-13 BARKOD OKUYUCU",
            BarcodeScanMode.QrCode => "KOLİ QR OKUYUCU",
            BarcodeScanMode.ProductLabel => "ETİKET / BARKOD / QR OKUYUCU",
            _ => "BARKOD & QR OKUYUCU"
        };

        var hintText = mode switch
        {
            BarcodeScanMode.Ean13 => "EAN-13 barkodu kırmızı çizgiye paralel hizalayın; otomatik okunacaktır.",
            BarcodeScanMode.QrCode => "Koli QR kodunu kare çerçevenin içine alın; otomatik okunacaktır.",
            BarcodeScanMode.ProductLabel => "Ürün etiketindeki EAN-13, Code-128/39 veya QR kodu çerçeveye hizalayın.",
            _ => "Barkodu veya QR kodu çerçeveye hizalayın; otomatik okunacaktır."
        };

        var badgeLbl = new Label
        {
            Text = badgeText,
            FontSize = 11,
            FontAttributes = FontAttributes.Bold,
            CharacterSpacing = 0.8,
            TextColor = isQr ? Color.FromArgb("#34D399") : Color.FromArgb("#38BDF8"),
            HorizontalTextAlignment = TextAlignment.Center
        };

        var titleLbl = new Label
        {
            Text = title,
            FontSize = 17,
            FontAttributes = FontAttributes.Bold,
            TextColor = Colors.White,
            HorizontalTextAlignment = TextAlignment.Center
        };

        var hintLbl = new Label
        {
            Text = hintText,
            FontSize = 12,
            TextColor = Color.FromArgb("#CBD5E1"),
            HorizontalTextAlignment = TextAlignment.Center,
            LineBreakMode = LineBreakMode.WordWrap
        };

        var torchLbl = new Label
        {
            Text = "⚡ Fener",
            FontSize = 12.5,
            FontAttributes = FontAttributes.Bold,
            TextColor = Colors.White,
            HorizontalTextAlignment = TextAlignment.Center,
            VerticalTextAlignment = TextAlignment.Center
        };
        var torchPill = new Border
        {
            HeightRequest = 42,
            BackgroundColor = Color.FromArgb("#1E293B"),
            Stroke = Color.FromArgb("#475569"),
            StrokeThickness = 1,
            StrokeShape = new RoundRectangle { CornerRadius = 21 },
            Content = torchLbl
        };
        var torchTap = new TapGestureRecognizer();
        torchTap.Tapped += (_, _) =>
        {
            UiComponents.TryHapticClick();
            _reader.IsTorchOn = !_reader.IsTorchOn;
            torchLbl.Text = _reader.IsTorchOn ? "⚡ Fener Açık" : "⚡ Fener";
            torchPill.BackgroundColor = _reader.IsTorchOn ? UiComponents.Amber : Color.FromArgb("#1E293B");
        };
        torchPill.GestureRecognizers.Add(torchTap);

        var cancelPill = new Border
        {
            HeightRequest = 42,
            BackgroundColor = Color.FromArgb("#331E293B"),
            Stroke = Color.FromArgb("#66E11D48"),
            StrokeThickness = 1,
            StrokeShape = new RoundRectangle { CornerRadius = 21 },
            Content = new Label
            {
                Text = "✕ Kapat",
                FontSize = 12.5,
                FontAttributes = FontAttributes.Bold,
                TextColor = Color.FromArgb("#FDA4AF"),
                HorizontalTextAlignment = TextAlignment.Center,
                VerticalTextAlignment = TextAlignment.Center
            }
        };
        var cancelTap = new TapGestureRecognizer();
        cancelTap.Tapped += async (_, _) =>
        {
            UiComponents.TryHapticClick();
            await CloseWithResultAsync(null);
        };
        cancelPill.GestureRecognizers.Add(cancelTap);

        var card = new Border
        {
            BackgroundColor = Color.FromArgb("#131B2E"),
            Stroke = Color.FromArgb("#243047"),
            StrokeThickness = 1,
            StrokeShape = new RoundRectangle { CornerRadius = 24 },
            Padding = new Thickness(18, 20),
            Margin = new Thickness(16),
            VerticalOptions = LayoutOptions.Center,
            Content = new VerticalStackLayout
            {
                Spacing = 14,
                Children =
                {
                    badgeLbl,
                    titleLbl,
                    previewFrame,
                    hintLbl,
                    UiComponents.TwoColGrid(torchPill, cancelPill, spacing: 10)
                }
            }
        };

        Content = new Grid
        {
            Children = { card }
        };
    }

    public Task<string?> WaitForCodeAsync() => _tcs.Task;

    protected override bool OnBackButtonPressed()
    {
        _reader.IsDetecting = false;
        _reader.IsTorchOn = false;
        _tcs.TrySetResult(null);
        return base.OnBackButtonPressed();
    }

    private async Task CloseWithResultAsync(string? value)
    {
        if (_handled) return;
        _handled = true;
        _reader.IsDetecting = false;
        _reader.IsTorchOn = false;
        _tcs.TrySetResult(value);
        await MainThread.InvokeOnMainThreadAsync(() => Navigation.PopModalAsync());
    }

    private async void OnBarcodesDetected(object? sender, BarcodeDetectionEventArgs e)
    {
        if (_handled) return;
        var first = e.Results?.FirstOrDefault()?.Value?.Trim();
        if (string.IsNullOrEmpty(first)) return;

        await CloseWithResultAsync(first);
    }
}
