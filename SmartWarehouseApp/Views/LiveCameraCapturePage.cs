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
using SmartWarehouse.Client.Models;
using SmartWarehouse.Client.Services;

namespace SmartWarehouse.Client.Views;

/// <summary>
/// Statik kılavuz çizgileri olmadan, kamera açıkken backend canlı analiz akışıyla
/// ArUco işaretini MAVİ, ürünü YEŞİL kaplayan, ekrana dokun-seç (Tap-to-Select),
/// anlık cm gösterimi ve isteğe bağlı Oto Çekim destekli canlı kamera ekranı.
/// </summary>
public class LiveCameraCapturePage : ContentPage
{
    private readonly CameraCaptureStage _stage;
    private readonly IWarehouseApiService _apiService;
    private readonly IFileLoggerService _logger;

    private readonly CameraView _cameraView;
    private readonly LiveDetectionOverlayDrawable _overlayDrawable;
    private readonly GraphicsView _overlayView;

    private readonly Label _arucoBadge;
    private readonly Label _productBadge;
    private readonly Label _liveDimsBadge;
    private readonly Label _statusHintLabel;
    private readonly Button _captureBtn;
    private readonly Button _flashBtn;
    private readonly Button _markerModeBtn;
    private readonly Button _autoCaptureBtn;
    private readonly Button _clearTapBtn;

    private readonly TaskCompletionSource<CapturedImageResult?> _tcs = new();
    private CancellationTokenSource? _lifecycleCts;

    private bool _isCapturing;
    private bool _closed;
    private bool _autoCaptureEnabled;
    private bool _markerOnProduct = true;
    private bool _torchRequested;
    private double? _tapNormX;
    private double? _tapNormY;
    private double? _lastPreviewAspect;

    // Oto çekim kararlılık takibi (3 ardışık kararlı kare ~1.2 sn)
    private double _prevCenterX = -1;
    private double _prevCenterY = -1;
    private double _prevDim = -1;
    private int _stableFrames;
    private const int RequiredStableFrames = 3;

    public LiveCameraCapturePage(
        CameraCaptureStage stage,
        IWarehouseApiService apiService,
        IFileLoggerService logger)
    {
        _stage = stage;
        _apiService = apiService;
        _logger = logger;

        bool isSide = stage == CameraCaptureStage.SideProfileView;
        Title = isSide ? "Yan Profil Çekimi" : "Üst Görsel Çekimi";
        BackgroundColor = Colors.Black;

        _cameraView = new CameraView
        {
            HorizontalOptions = LayoutOptions.Fill,
            VerticalOptions = LayoutOptions.Fill,
            CameraFlashMode = CameraFlashMode.Off
        };
        _cameraView.MediaCaptured += OnMediaCaptured;

        _overlayDrawable = new LiveDetectionOverlayDrawable { IsSideView = isSide };
        _overlayView = new GraphicsView
        {
            Drawable = _overlayDrawable,
            HorizontalOptions = LayoutOptions.Fill,
            VerticalOptions = LayoutOptions.Fill
        };
        _overlayView.StartInteraction += OnOverlayTapped;

        // --- ÜST ÇUBUK: İptal | Başlık + Canlı Rozetler | Flaş ---
        var cancelBtn = UiComponents.StyledButton("İptal", Color.FromArgb("#CC1E293B"), height: 36, fontSize: 12);
        cancelBtn.WidthRequest = 68;
        cancelBtn.Clicked += async (_, _) => await CloseAsync(null);

        var headerTitle = new Label
        {
            Text = isSide ? "2. Yan Profil" : "1. Üst Görsel",
            TextColor = Colors.White,
            FontSize = 14,
            FontAttributes = FontAttributes.Bold,
            HorizontalTextAlignment = TextAlignment.Center
        };

        _arucoBadge = MakeStatusPill("ArUco …", Color.FromArgb("#475569"));
        _productBadge = MakeStatusPill("Ürün …", Color.FromArgb("#475569"));
        _liveDimsBadge = MakeStatusPill("— cm", Color.FromArgb("#1E3A5F"));
        _liveDimsBadge.IsVisible = false;

        var badgeRow = new HorizontalStackLayout
        {
            Spacing = 6,
            HorizontalOptions = LayoutOptions.Center,
            Children = { _arucoBadge, _productBadge, _liveDimsBadge }
        };

        var centerStack = new VerticalStackLayout
        {
            Spacing = 4,
            VerticalOptions = LayoutOptions.Center,
            Children = { headerTitle, badgeRow }
        };

        _flashBtn = UiComponents.StyledButton("Fener", Color.FromArgb("#CC334155"), height: 36, fontSize: 12);
        _flashBtn.WidthRequest = 74;
        _flashBtn.Clicked += async (_, _) =>
        {
            // Android CameraX gerçek sürekli fener (ICameraControl.EnableTorch) + çekimde açık kalma
            _torchRequested = !_torchRequested;
            _cameraView.CameraFlashMode = CameraFlashMode.Off;
            _cameraView.IsTorchOn = _torchRequested;
            bool ok = await CameraPreviewFrameGrabber.TrySetTorchAsync(_cameraView, _torchRequested);
            if (!ok && _torchRequested)
            {
                // Kamera henüz tam bağlanmadıysa 250ms sonra bir kez daha dene
                await Task.Delay(250);
                ok = await CameraPreviewFrameGrabber.TrySetTorchAsync(_cameraView, _torchRequested);
            }
            _flashBtn.Text = _torchRequested ? "Fener ✓" : "Fener";
            _flashBtn.BackgroundColor = _torchRequested ? UiComponents.Amber : Color.FromArgb("#CC334155");
            if (!ok && _torchRequested)
            {
                _statusHintLabel.Text = "Fener açılıyor — kamera hazır değilse 1 sn sonra tekrar dokunun.";
            }
        };

        var topBarGrid = new Grid
        {
            ColumnSpacing = 6,
            ColumnDefinitions =
            {
                new ColumnDefinition(GridLength.Auto),
                new ColumnDefinition(GridLength.Star),
                new ColumnDefinition(GridLength.Auto)
            }
        };
        topBarGrid.Add(cancelBtn, 0, 0);
        topBarGrid.Add(centerStack, 1, 0);
        topBarGrid.Add(_flashBtn, 2, 0);

        var topBar = new Border
        {
            BackgroundColor = Color.FromArgb("#BB0F172A"),
            StrokeThickness = 0,
            Padding = new Thickness(10, 12),
            VerticalOptions = LayoutOptions.Start,
            Content = topBarGrid
        };

        // --- ALT ÇUBUK: Canlı İpucu | Oto Çekim + Seçimi Temizle + Sistem Kamerası | Fotoğraf Çek ---
        _statusHintLabel = new Label
        {
            Text = "Kamera hazırlanıyor... Yanlış nesne seçilirse ürünün üstüne dokunun.",
            TextColor = Color.FromArgb("#E2E8F0"),
            FontSize = 11.5,
            HorizontalTextAlignment = TextAlignment.Center,
            LineBreakMode = LineBreakMode.WordWrap
        };

        _markerModeBtn = UiComponents.StyledButton("Marker: Üstünde", Color.FromArgb("#CC0284C7"), height: 36, fontSize: 11.5);
        _markerModeBtn.CornerRadius = 18;
        _markerModeBtn.Clicked += (_, _) =>
        {
            _markerOnProduct = !_markerOnProduct;
            _stableFrames = 0;
            _overlayDrawable.AutoCaptureProgress = 0f;
            _markerModeBtn.Text = _markerOnProduct ? "Marker: Üstünde" : "Marker: Yanda";
            _markerModeBtn.BackgroundColor = _markerOnProduct ? Color.FromArgb("#CC0284C7") : Color.FromArgb("#CC475569");
            _statusHintLabel.Text = _markerOnProduct
                ? "Mod: ArUco kutu üstünde (yeşil alan marker altını da kaplar)."
                : "Mod: ArUco kutunun yanında (masada).";
            _overlayView.Invalidate();
        };

        _autoCaptureBtn = UiComponents.StyledButton("Oto Çekim: Kapalı", Color.FromArgb("#CC334155"), height: 36, fontSize: 11.5);
        _autoCaptureBtn.CornerRadius = 18;
        _autoCaptureBtn.Clicked += (_, _) =>
        {
            _autoCaptureEnabled = !_autoCaptureEnabled;
            _stableFrames = 0;
            _overlayDrawable.AutoCaptureProgress = 0f;
            _autoCaptureBtn.Text = _autoCaptureEnabled ? "Oto Çekim: Açık" : "Oto Çekim: Kapalı";
            _autoCaptureBtn.BackgroundColor = _autoCaptureEnabled ? UiComponents.AccentBlue : Color.FromArgb("#CC334155");
            _overlayView.Invalidate();
        };

        _clearTapBtn = UiComponents.StyledButton("Seçimi Sıfırla", Color.FromArgb("#CC7C2D12"), height: 36, fontSize: 11.5);
        _clearTapBtn.CornerRadius = 18;
        _clearTapBtn.IsVisible = false;
        _clearTapBtn.Clicked += (_, _) =>
        {
            _tapNormX = null;
            _tapNormY = null;
            _overlayDrawable.TapNormX = null;
            _overlayDrawable.TapNormY = null;
            _clearTapBtn.IsVisible = false;
            _stableFrames = 0;
            _overlayView.Invalidate();
        };

        var nativeCamBtn = UiComponents.StyledButton("Sistem Kamerası", Color.FromArgb("#CC334155"), height: 36, fontSize: 11.5);
        nativeCamBtn.CornerRadius = 18;
        nativeCamBtn.Clicked += async (_, _) =>
        {
            await CloseAsync(new CapturedImageResult(
                Array.Empty<byte>(), "image/jpeg", "fallback.jpg",
                ErrorMessage: null,
                RequestSystemCameraFallback: true,
                MarkerOnProduct: _markerOnProduct));
        };

        var modeRow = UiComponents.TwoColGrid(_markerModeBtn, _autoCaptureBtn, spacing: 8);

        var secondaryRow = new Grid
        {
            ColumnSpacing = 8,
            ColumnDefinitions =
            {
                new ColumnDefinition(GridLength.Star),
                new ColumnDefinition(GridLength.Auto)
            }
        };
        secondaryRow.Add(nativeCamBtn, 0, 0);
        secondaryRow.Add(_clearTapBtn, 1, 0);

        _captureBtn = UiComponents.StyledButton("Fotoğraf Çek", UiComponents.BrandPrimary, height: 50, fontSize: 15);
        _captureBtn.CornerRadius = 25;
        SemanticProperties.SetDescription(_captureBtn, "Canlı kamera önizlemesinden ölçüm fotoğrafı çeker");
        _captureBtn.Clicked += async (_, _) => await CaptureNowAsync();

        var bottomBar = new Border
        {
            BackgroundColor = Color.FromArgb("#BB0F172A"),
            StrokeThickness = 0,
            Padding = new Thickness(14, 10, 14, 20),
            VerticalOptions = LayoutOptions.End,
            Content = new VerticalStackLayout
            {
                Spacing = 8,
                Children = { _statusHintLabel, modeRow, secondaryRow, _captureBtn }
            }
        };

        Content = new Grid
        {
            Children = { _cameraView, _overlayView, topBar, bottomBar }
        };
    }

    public Task<CapturedImageResult?> WaitForResultAsync() => _tcs.Task;

    private static Label MakeStatusPill(string text, Color bg) => new()
    {
        Text = text,
        FontSize = 11,
        FontAttributes = FontAttributes.Bold,
        TextColor = Colors.White,
        BackgroundColor = bg,
        Padding = new Thickness(8, 3)
    };

    private void OnOverlayTapped(object? sender, TouchEventArgs e)
    {
        if (_closed || _isCapturing || e.Touches.Length == 0) return;
        double w = _overlayView.Width;
        double h = _overlayView.Height;
        if (w <= 1 || h <= 1) return;

        var pt = e.Touches[0];
        // Üst/alt kontrol çubuğu alanındaki tıklamaları yoksay
        if (pt.Y < 75 || pt.Y > h - 145) return;

        _tapNormX = Math.Clamp(pt.X / w, 0.02, 0.98);
        _tapNormY = Math.Clamp(pt.Y / h, 0.02, 0.98);
        _overlayDrawable.TapNormX = _tapNormX;
        _overlayDrawable.TapNormY = _tapNormY;
        _clearTapBtn.IsVisible = true;
        _stableFrames = 0;
        _overlayDrawable.AutoCaptureProgress = 0f;
        _statusHintLabel.Text = "Ürün hedeflendi — yeşil alan bu nesneye kilitleniyor...";
        _overlayView.Invalidate();
    }

    protected override async void OnAppearing()
    {
        base.OnAppearing();
        await StartPreviewAndLiveDetectAsync();
    }

    protected override void OnDisappearing()
    {
        _lifecycleCts?.Cancel();
        MainThread.BeginInvokeOnMainThread(() => _ = StopCameraOnMainThreadAsync(disconnect: false));
        base.OnDisappearing();
    }

    protected override bool OnBackButtonPressed()
    {
        _ = CloseAsync(null);
        return true;
    }

    private async Task StartPreviewAndLiveDetectAsync()
    {
        _lifecycleCts?.Cancel();
        _lifecycleCts?.Dispose();
        _lifecycleCts = new CancellationTokenSource();
        var ct = _lifecycleCts.Token;

        // Canlı analiz döngüsünü KOŞULSUZ başlat (StartCameraPreview hata verse bile önizleme akışı çalışmaya devam eder)
        _ = Task.Run(() => RunLiveDetectionLoopAsync(ct), ct);

        try
        {
            // Modal 2./3. açılışlarda Handler bağlanana kadar bekle (Unable to retrieve Handler hatasını önler)
            for (int wait = 0; wait < 50 && _cameraView.Handler == null && !ct.IsCancellationRequested; wait++)
            {
                await Task.Delay(50, ct);
            }
            if (ct.IsCancellationRequested || _closed || _cameraView.Handler == null)
                return;

            await MainThread.InvokeOnMainThreadAsync(async () =>
            {
                if (ct.IsCancellationRequested || _closed) return;
                var cameras = await _cameraView.GetAvailableCameras(ct);
                var rear = cameras?.FirstOrDefault(c => c.Position == CameraPosition.Rear)
                           ?? cameras?.FirstOrDefault();
                if (rear != null && _cameraView.SelectedCamera?.DeviceId != rear.DeviceId)
                {
                    _cameraView.SelectedCamera = rear;
                }

                await _cameraView.StartCameraPreview(ct);
                if (_torchRequested)
                {
                    await CameraPreviewFrameGrabber.TrySetTorchAsync(_cameraView, true);
                }
                _statusHintLabel.Text = "ArUco (mavi) ve ürün (yeşil) otomatik aranıyor; ürüne dokunarak seçebilirsiniz.";
            });
        }
        catch (OperationCanceledException)
        {
            // Normal kapanış
        }
        catch (Exception ex)
        {
            // CameraView bazen ConnectHandler içinde önizlemeyi kendisi başlatmış olabilir; canlı analiz yine de aktiftir
            _logger.Error("Canlı kamera önizleme başlatma uyarısı", ex);
        }
    }

    private async Task RunLiveDetectionLoopAsync(CancellationToken ct)
    {
        bool isSide = _stage == CameraCaptureStage.SideProfileView;
        // Önizleme yüzeyinin hazır olması için kısa bekleme
        try { await Task.Delay(350, ct); } catch (OperationCanceledException) { return; }

        while (!ct.IsCancellationRequested && !_closed)
        {
            if (_isCapturing)
            {
                try { await Task.Delay(150, ct); } catch (OperationCanceledException) { break; }
                continue;
            }

            try
            {
                // Yan açıda uzaktaki 5x5 cm ArUco'nun net okunabilmesi için 840px / kalite 80
                var snap = await CameraPreviewFrameGrabber.GrabPreviewJpegAsync(_cameraView, maxEdgePx: 840, jpegQuality: 80);
                if (snap == null || snap.JpegBytes.Length == 0)
                {
                    await Task.Delay(250, ct);
                    continue;
                }

                _lastPreviewAspect = snap.AspectRatio;
                using var reqCts = CancellationTokenSource.CreateLinkedTokenSource(ct);
                reqCts.CancelAfter(TimeSpan.FromSeconds(3));

                var det = await _apiService.LiveDetectFrameAsync(
                    snap.JpegBytes,
                    isSideView: isSide,
                    tapX: _tapNormX,
                    tapY: _tapNormY,
                    markerOnProduct: _markerOnProduct,
                    ct: reqCts.Token);

                if (ct.IsCancellationRequested || _closed || _isCapturing)
                    break;

                if (det != null)
                {
                    bool triggerAuto = EvaluateStability(det);
                    await MainThread.InvokeOnMainThreadAsync(() => ApplyLiveDetectionToUi(det));
                    if (triggerAuto)
                    {
                        await MainThread.InvokeOnMainThreadAsync(async () => await CaptureNowAsync());
                        break;
                    }
                }
            }
            catch (OperationCanceledException)
            {
                if (ct.IsCancellationRequested) break;
            }
            catch (Exception ex)
            {
                _logger.Error("Canlı kare tespit döngüsü uyarısı", ex);
                try { await Task.Delay(500, ct); } catch (OperationCanceledException) { break; }
            }

            try { await Task.Delay(160, ct); } catch (OperationCanceledException) { break; }
        }
    }

    private bool EvaluateStability(LiveDetectResponseDto det)
    {
        if (!_autoCaptureEnabled || !det.MarkerDetected || !det.ProductDetected || det.ProductQuadNorm is not { Count: >= 8 })
        {
            _stableFrames = 0;
            _overlayDrawable.AutoCaptureProgress = 0f;
            return false;
        }

        double cx = (det.ProductQuadNorm[0] + det.ProductQuadNorm[2] + det.ProductQuadNorm[4] + det.ProductQuadNorm[6]) * 0.25;
        double cy = (det.ProductQuadNorm[1] + det.ProductQuadNorm[3] + det.ProductQuadNorm[5] + det.ProductQuadNorm[7]) * 0.25;
        double dim = det.EstimatedPrimaryCm ?? 0.0;

        bool isClose = _prevCenterX >= 0 &&
                       Math.Abs(cx - _prevCenterX) < 0.05 &&
                       Math.Abs(cy - _prevCenterY) < 0.05 &&
                       (_prevDim <= 0 || Math.Abs(dim - _prevDim) / _prevDim < 0.08);

        _prevCenterX = cx;
        _prevCenterY = cy;
        _prevDim = dim;

        _stableFrames = isClose ? _stableFrames + 1 : 1;
        _overlayDrawable.AutoCaptureProgress = Math.Min(1f, _stableFrames / (float)RequiredStableFrames);
        return _stableFrames >= RequiredStableFrames;
    }

    private void ApplyLiveDetectionToUi(LiveDetectResponseDto det)
    {
        if (_closed) return;

        _overlayDrawable.LatestDetection = det;

        if (det.MarkerDetected)
        {
            _arucoBadge.Text = $"ArUco #{det.MarkerId ?? 0} ✓";
            _arucoBadge.BackgroundColor = Color.FromArgb("#0284C7");
        }
        else
        {
            _arucoBadge.Text = "ArUco ✗";
            _arucoBadge.BackgroundColor = Color.FromArgb("#475569");
        }

        if (det.ProductDetected)
        {
            _productBadge.Text = "Ürün ✓";
            _productBadge.BackgroundColor = UiComponents.Emerald;
        }
        else
        {
            _productBadge.Text = "Ürün ✗";
            _productBadge.BackgroundColor = Color.FromArgb("#475569");
        }

        if (det.ProductDetected && det.EstimatedPrimaryCm.HasValue)
        {
            bool isSide = _stage == CameraCaptureStage.SideProfileView;
            _liveDimsBadge.Text = isSide
                ? $"H≈{det.EstimatedPrimaryCm.Value:0.0} cm"
                : det.EstimatedSecondaryCm.HasValue
                    ? $"{det.EstimatedPrimaryCm.Value:0.0}×{det.EstimatedSecondaryCm.Value:0.0} cm"
                    : $"{det.EstimatedPrimaryCm.Value:0.0} cm";
            _liveDimsBadge.IsVisible = true;
        }
        else
        {
            _liveDimsBadge.IsVisible = false;
        }

        bool ready = det.MarkerDetected && det.ProductDetected;
        if (!_isCapturing)
        {
            _captureBtn.BackgroundColor = ready ? UiComponents.Emerald : UiComponents.BrandPrimary;
            _captureBtn.Text = ready ? "Fotoğraf Çek ✓" : "Fotoğraf Çek";
        }

        if (!string.IsNullOrWhiteSpace(det.StatusHint))
        {
            _statusHintLabel.Text = _autoCaptureEnabled && ready
                ? $"{det.StatusHint} • Oto çekim hazırlanıyor ({_stableFrames}/{RequiredStableFrames})..."
                : $"{det.StatusHint} • Farklı nesne için ekrana dokunun.";
        }

        _overlayView.Invalidate();
    }

    private async Task StopCameraOnMainThreadAsync(bool disconnect)
    {
        try
        {
            await MainThread.InvokeOnMainThreadAsync(async () =>
            {
                if (_cameraView.Handler == null) return;
                await CameraPreviewFrameGrabber.TrySetTorchAsync(_cameraView, false);
                _cameraView.IsTorchOn = false;
                try
                {
                    _cameraView.StopCameraPreview();
                }
                catch (Exception ex)
                {
                    _logger.Error("StopCameraPreview uyarısı", ex);
                }

                if (disconnect)
                {
                    try
                    {
                        _cameraView.Handler?.DisconnectHandler();
                    }
                    catch (Exception ex)
                    {
                        _logger.Error("CameraView DisconnectHandler uyarısı", ex);
                    }
                }
            });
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
        _lifecycleCts?.Cancel();
        _cameraView.MediaCaptured -= OnMediaCaptured;

        // CameraX UnbindAll mutlaka MainThread üzerinde çağrılmalıdır!
        await StopCameraOnMainThreadAsync(disconnect: true);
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
            double? aspect = _lastPreviewAspect ?? (_overlayView.Height > 1 ? _overlayView.Width / _overlayView.Height : null);

            await CloseAsync(new CapturedImageResult(
                bytes,
                contentType,
                fileName,
                ErrorMessage: null,
                RequestSystemCameraFallback: false,
                TapNormX: _tapNormX,
                TapNormY: _tapNormY,
                PreviewAspect: aspect,
                MarkerOnProduct: _markerOnProduct));
        }
        catch (Exception ex)
        {
            _logger.Error("MediaCaptured okuma hatası", ex);
            await CloseAsync(new CapturedImageResult(Array.Empty<byte>(), "image/jpeg", "capture.jpg", ex.Message));
        }
    }
}
