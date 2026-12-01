using System;
using System.Linq;
using System.Threading.Tasks;
using Microsoft.Maui.ApplicationModel;
using Microsoft.Maui.Controls;
using Microsoft.Maui.Graphics;
using ZXing.Net.Maui;
using ZXing.Net.Maui.Controls;

namespace SmartWarehouse.Client.Views;

/// <summary>
/// P1-4: ZXing.Net.MAUI ile cihaz içi anlık (ağ gidiş-dönüşsüz) EAN-13 ve Koli QR tarama ekranı.
/// </summary>
public class LiveBarcodeScannerPage : ContentPage
{
    private readonly CameraBarcodeReaderView _reader;
    private readonly TaskCompletionSource<string?> _tcs = new();
    private bool _handled;

    public LiveBarcodeScannerPage(string title = "Canlı Barkod / QR Tarayıcı")
    {
        Title = title;
        BackgroundColor = Colors.Black;

        _reader = new CameraBarcodeReaderView
        {
            IsDetecting = true,
            Options = new BarcodeReaderOptions
            {
                Formats = BarcodeFormat.Ean13 | BarcodeFormat.QrCode,
                AutoRotate = true,
                Multiple = false
            }
        };
        _reader.BarcodesDetected += OnBarcodesDetected;

        var hint = new Label
        {
            Text = "Barkodu (EAN-13) veya Koli QR kodunu çerçeveye hizalayın",
            TextColor = Colors.White,
            BackgroundColor = Color.FromArgb("#88000000"),
            Padding = 10,
            HorizontalTextAlignment = TextAlignment.Center,
            VerticalOptions = LayoutOptions.Start
        };

        var cancelBtn = new Button
        {
            Text = "Kapat",
            BackgroundColor = Color.FromArgb("#334155"),
            TextColor = Colors.White,
            Margin = 20,
            VerticalOptions = LayoutOptions.End
        };
        cancelBtn.Clicked += async (_, _) =>
        {
            _reader.IsDetecting = false;
            _tcs.TrySetResult(null);
            await Navigation.PopModalAsync();
        };

        Content = new Grid { Children = { _reader, hint, cancelBtn } };
    }

    public Task<string?> WaitForCodeAsync() => _tcs.Task;

    private async void OnBarcodesDetected(object? sender, BarcodeDetectionEventArgs e)
    {
        if (_handled) return;
        var first = e.Results?.FirstOrDefault()?.Value?.Trim();
        if (string.IsNullOrEmpty(first)) return;

        _handled = true;
        _reader.IsDetecting = false;
        _tcs.TrySetResult(first);
        await MainThread.InvokeOnMainThreadAsync(() => Navigation.PopModalAsync());
    }
}
