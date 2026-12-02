using System;
using System.IO;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using CommunityToolkit.Maui.Core;
using CommunityToolkit.Maui.Views;
using Microsoft.Maui.ApplicationModel;
using Microsoft.Maui.Controls;
using Microsoft.Maui.Controls.Shapes;
using Microsoft.Maui.Graphics;
using SmartWarehouse.Client.Services;

namespace SmartWarehouse.Client.Views;

/// <summary>
/// P1-5: CommunityToolkit.Maui.Camera üzerinde canlı kamera önizlemesi + ArUcoMarkerOverlayDrawable bindirmesi.
/// Arka kamera seçimi, önizleme yaşam döngüsü (OnAppearing/OnDisappearing), geri tuşu güvenliği,
/// flaş kontrolü ve sistem kamerasına tek tıkla geçiş yedeği içerir.
/// </summary>
public class LiveCameraCapturePage : ContentPage
{
    private readonly CameraView _cameraView;
    private readonly Button _captureBtn;
    private readonly Button _flashBtn;
    private readonly Label _statusHintLabel;
    private readonly TaskCompletionSource<CapturedImageResult?> _tcs = new();
    private readonly IFileLoggerService _logger;
    private CancellationTokenSource? _previewCts;
    private bool _isCapturing;
    private bool _closed;

    public LiveCameraCapturePage(CameraCaptureStage stage, IFileLoggerService logger)
    {
        _logger = logger;
        Title = stage == CameraCaptureStage.TopDownView ? "Üst Görsel Çekimi" : "Yan Profil Çekimi";
        BackgroundColor = Colors.Black;

        _cameraView = new CameraView
        {
            HorizontalOptions = LayoutOptions.Fill,
            VerticalOptions = LayoutOptions.Fill,
            CameraFlashMode = CameraFlashMode.Off
        };
        _cameraView.MediaCaptured += OnMediaCaptured;

        var overlay = new GraphicsView
        {
            Drawable = new ArUcoMarkerOverlayDrawable { CurrentStage = stage, IsQualityReady = true },
            InputTransparent = true,
            HorizontalOptions = LayoutOptions.Fill,
            VerticalOptions = LayoutOptions.Fill
        };

        var cancelBtn = UiComponents.StyledButton("İptal", Color.FromArgb("#CC1E293B"), height: 38, fontSize: 13);
        cancelBtn.WidthRequest = 74;
        cancelBtn.Clicked += async (_, _) => await CloseAsync(null);

        var headerTitle = new Label
        {
            Text = stage == CameraCaptureStage.TopDownView ? "1. Üst Görsel (Kuşbakışı)" : "2. Yan Profil Görseli",
            TextColor = Colors.White,
            FontSize = 15,
            FontAttributes = FontAttributes.Bold,
            VerticalOptions = LayoutOptions.Center,
            HorizontalTextAlignment = TextAlignment.Center
        };

        _flashBtn = UiComponents.StyledButton("Flaş: Off", Color.FromArgb("#CC334155"), height: 38, fontSize: 12);
        _flashBtn.WidthRequest = 86;
        _flashBtn.Clicked += (_, _) =>
        {
            _cameraView.CameraFlashMode = _cameraView.CameraFlashMode == CameraFlashMode.Off
                ? CameraFlashMode.On
                : CameraFlashMode.Off;
            bool isOn = _cameraView.CameraFlashMode == CameraFlashMode.On;
            _flashBtn.Text = isOn ? "Flaş: On" : "Flaş: Off";
            _flashBtn.BackgroundColor = isOn ? UiComponents.Amber : Color.FromArgb("#CC334155");
        };

        var topBarGrid = new Grid
        {
            ColumnSpacing = 8,
            ColumnDefinitions =
            {
                new ColumnDefinition(GridLength.Auto),
                new ColumnDefinition(GridLength.Star),
                new ColumnDefinition(GridLength.Auto)
            }
        };
        topBarGrid.Add(cancelBtn, 0, 0);
        topBarGrid.Add(headerTitle, 1, 0);
        topBarGrid.Add(_flashBtn, 2, 0);

        var topBar = new Border
        {
            BackgroundColor = Color.FromArgb("#AA0F172A"),
            StrokeThickness = 0,
            Padding = new Thickness(12, 14),
            VerticalOptions = LayoutOptions.Start,
            Content = topBarGrid
        };

        _statusHintLabel = new Label
        {
            Text = "Kamera hazırlanıyor...",
            TextColor = Color.FromArgb("#E2E8F0"),
            FontSize = 12,
            HorizontalTextAlignment = TextAlignment.Center,
            IsVisible = true
        };

        _captureBtn = UiComponents.StyledButton("Fotoğraf Çek", UiComponents.Emerald, height: 50, fontSize: 15);
        _captureBtn.CornerRadius = 25;
        SemanticProperties.SetDescription(_captureBtn, "Canlı kamera önizlemesinden ölçüm fotoğrafı çeker");
        _captureBtn.Clicked += async (_, _) => await CaptureNowAsync();

        var nativeCamBtn = UiComponents.StyledButton("Sistem Kamerası", Color.FromArgb("#CC334155"), height: 42, fontSize: 13);
        nativeCamBtn.CornerRadius = 21;
        nativeCamBtn.Clicked += async (_, _) =>
        {
            await CloseAsync(new CapturedImageResult(
                Array.Empty<byte>(), "image/jpeg", "fallback.jpg",
                ErrorMessage: null,
                RequestSystemCameraFallback: true));
        };

        var bottomBar = new Border
        {
            BackgroundColor = Color.FromArgb("#AA0F172A"),
            StrokeThickness = 0,
            Padding = new Thickness(16, 12, 16, 22),
            VerticalOptions = LayoutOptions.End,
            Content = new VerticalStackLayout
            {
                Spacing = 8,
                Children =
                {
                    _statusHintLabel,
                    _captureBtn,
                    nativeCamBtn
                }
            }
        };

        Content = new Grid
        {
            Children = { _cameraView, overlay, topBar, bottomBar }
        };
    }

    public Task<CapturedImageResult?> WaitForResultAsync() => _tcs.Task;

    protected override async void OnAppearing()
    {
        base.OnAppearing();
        await StartPreviewSafeAsync();
    }

    protected override void OnDisappearing()
    {
        StopPreviewSafe();
        base.OnDisappearing();
    }

    protected override bool OnBackButtonPressed()
    {
        _ = CloseAsync(null);
        return true;
    }

    private async Task StartPreviewSafeAsync()
    {
        _previewCts?.Cancel();
        _previewCts?.Dispose();
        _previewCts = new CancellationTokenSource();
        var ct = _previewCts.Token;

        try
        {
            var cameras = await _cameraView.GetAvailableCameras(ct);
            var rear = cameras?.FirstOrDefault(c => c.Position == CameraPosition.Rear)
                       ?? cameras?.FirstOrDefault();
            if (rear != null)
            {
                _cameraView.SelectedCamera = rear;
            }

            await _cameraView.StartCameraPreview(ct);
            await MainThread.InvokeOnMainThreadAsync(() =>
            {
                _statusHintLabel.Text = "ArUco kartını sol yeşil çerçeveye, ürünü mavi alana hizalayın.";
            });
        }
        catch (OperationCanceledException)
        {
            // Sayfa kapandıysa sessizce çık
        }
        catch (Exception ex)
        {
            _logger.Error("Canlı kamera önizleme başlatma hatası", ex);
            await MainThread.InvokeOnMainThreadAsync(() =>
            {
                _statusHintLabel.Text = "Canlı önizleme başlatılamadı; aşağıdaki 'Sistem Kamerası' butonunu kullanabilirsiniz.";
            });
        }
    }

    private void StopPreviewSafe()
    {
        try
        {
            _previewCts?.Cancel();
            _cameraView.StopCameraPreview();
        }
        catch (Exception ex)
        {
            _logger.Error("Kamera önizleme durdurma uyarısı", ex);
        }
    }

    private async Task CaptureNowAsync()
    {
        if (_isCapturing || _closed) return;
        _isCapturing = true;
        _captureBtn.IsEnabled = false;
        _captureBtn.Text = "Çekiliyor...";

        try
        {
            await _cameraView.CaptureImage(CancellationToken.None);
        }
        catch (Exception ex)
        {
            _isCapturing = false;
            _captureBtn.IsEnabled = true;
            _captureBtn.Text = "Fotoğraf Çek";
            _logger.Error("Canlı kamera çekim hatası", ex);
            await DisplayAlertAsync(
                "Kamera Hatası",
                $"Fotoğraf çekilemedi: {ex.Message}\n'Sistem Kamerası' butonunu deneyebilirsiniz.",
                "Tamam");
        }
    }

    private async Task CloseAsync(CapturedImageResult? result)
    {
        if (_closed) return;
        _closed = true;
        _cameraView.MediaCaptured -= OnMediaCaptured;
        StopPreviewSafe();
        _tcs.TrySetResult(result);
        await MainThread.InvokeOnMainThreadAsync(async () =>
        {
            if (Navigation.ModalStack.Count > 0)
                await Navigation.PopModalAsync();
        });
    }

    private async void OnMediaCaptured(object? sender, MediaCapturedEventArgs e)
    {
        try
        {
            using var ms = new MemoryStream();
            await e.Media.CopyToAsync(ms);
            var bytes = ms.ToArray();
            var (contentType, fileName) = CameraMediaHelper.DetectContentType(bytes, "live_capture.jpg");
            await CloseAsync(new CapturedImageResult(bytes, contentType, fileName));
        }
        catch (Exception ex)
        {
            _logger.Error("MediaCaptured okuma hatası", ex);
            await CloseAsync(new CapturedImageResult(Array.Empty<byte>(), "image/jpeg", "capture.jpg", ex.Message));
        }
    }
}
