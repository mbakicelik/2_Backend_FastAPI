using System;
using System.Collections.Generic;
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
/// iOS Pro Camera tarzında sade, hızlı ve modern canlı ölçüm kamerası.
/// Üstte kompakt cam durum çubuğu, altta tek satır mod kapsülleri ve gerçek
/// iOS deklanşör halkası ile kamera görüntüsünün %75+'sini açık bırakır.
/// </summary>
public class LiveCameraCapturePage : ContentPage
{
    private readonly CameraCaptureStage _stage;
    private readonly IWarehouseApiService _apiService;
    private readonly IFileLoggerService _logger;

    private readonly CameraView _cameraView;
    private readonly LiveDetectionOverlayDrawable _overlayDrawable;
    private readonly GraphicsView _overlayView;

    private readonly Border _arucoPill;
    private readonly Label _arucoPillText;
    private readonly Border _productPill;
    private readonly Label _productPillText;
    private readonly Border _dimsPill;
    private readonly Label _dimsPillText;

    private readonly Label _statusHintLabel;
    private readonly Border _flashPill;
    private readonly Label _flashPillText;
    private readonly Border _markerChip;
    private readonly Label _markerChipText;
    private readonly Border _autoChip;
    private readonly Label _autoChipText;
    private readonly Border _clearTapChip;
    private readonly Border _shutterOuter;
    private readonly Border _shutterInner;
    private readonly Label _readyIndicatorText;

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
    private double? _lastEstimatedPrimaryCm;
    private double? _lastEstimatedSecondaryCm;
    private readonly double? _expectedHorizCm1;
    private readonly double? _expectedHorizCm2;

    // Oto çekim kararlılık takibi (3 ardışık kararlı kare ~1.2 sn)
    private double _prevCenterX = -1;
    private double _prevCenterY = -1;
    private double _prevDim = -1;
    private int _stableFrames;
    private const int RequiredStableFrames = 3;

    // Seçenek 1: Zamansal EMA yumuşatma + tek karelik zıplama reddi
    private readonly LiveOverlaySmoother _smoother = new();

    // Android CameraX ardışık iki oturum arasında donanımı asenkron serbest bıraktığı için minimum bekleme
    private static DateTime _lastCameraClosedUtc = DateTime.MinValue;
    private const int MinCameraReopenCooldownMs = 450;

    public LiveCameraCapturePage(
        CameraCaptureStage stage,
        IWarehouseApiService apiService,
        IFileLoggerService logger,
        double? expectedHorizCm1 = null,
        double? expectedHorizCm2 = null)
    {
        _stage = stage;
        _apiService = apiService;
        _logger = logger;
        _expectedHorizCm1 = expectedHorizCm1;
        _expectedHorizCm2 = expectedHorizCm2;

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

        // --- ÜST CAM ÇUBUK: [✕] | Başlık + Yuvarlatılmış Rozetler | [Fener] ---
        var closeBtn = MakeCircleIconPill("✕", 38, Color.FromArgb("#A60F172A"), Color.FromArgb("#38FFFFFF"), async () => await CloseAsync(null));

        var headerTitle = new Label
        {
            Text = isSide ? "2. Yan Profil" : "1. Üst Görsel",
            TextColor = Colors.White,
            FontSize = 14,
            FontAttributes = FontAttributes.Bold,
            HorizontalTextAlignment = TextAlignment.Center
        };

        (_arucoPill, _arucoPillText) = MakeStatusBadge("ArUco …", Color.FromArgb("#99334155"));
        (_productPill, _productPillText) = MakeStatusBadge("Ürün …", Color.FromArgb("#99334155"));
        (_dimsPill, _dimsPillText) = MakeStatusBadge("— cm", Color.FromArgb("#CC1D4ED8"));
        _dimsPill.IsVisible = false;

        var badgeRow = new HorizontalStackLayout
        {
            Spacing = 6,
            HorizontalOptions = LayoutOptions.Center,
            Children = { _arucoPill, _productPill, _dimsPill }
        };

        var centerStack = new VerticalStackLayout
        {
            Spacing = 5,
            VerticalOptions = LayoutOptions.Center,
            Children = { headerTitle, badgeRow }
        };

        (_flashPill, _flashPillText) = MakeInteractivePill("⚡ Fener", 34, Color.FromArgb("#A60F172A"), Color.FromArgb("#38FFFFFF"), ToggleTorchAsync);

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
        topBarGrid.Add(closeBtn, 0, 0);
        topBarGrid.Add(centerStack, 1, 0);
        topBarGrid.Add(_flashPill, 2, 0);

        var topBar = new Border
        {
            BackgroundColor = Color.FromArgb("#9E090E1A"),
            StrokeThickness = 0,
            Padding = new Thickness(14, 12, 14, 10),
            VerticalOptions = LayoutOptions.Start,
            Content = topBarGrid
        };

        // --- ALT iOS KONTROL GÜVERTESİ ---
        _statusHintLabel = new Label
        {
            Text = "ArUco (mavi) ve ürün (yeşil) aranıyor — dokunarak hedef seçebilirsiniz",
            TextColor = Color.FromArgb("#E2E8F0"),
            FontSize = 11,
            HorizontalTextAlignment = TextAlignment.Center,
            LineBreakMode = LineBreakMode.TailTruncation
        };

        (_markerChip, _markerChipText) = MakeInteractivePill(
            "Marker: Üstünde",
            30,
            Color.FromArgb("#D90284C7"),
            Color.FromArgb("#5538BDF8"),
            () =>
            {
                _markerOnProduct = !_markerOnProduct;
                _stableFrames = 0;
                _smoother.Reset();
                _overlayDrawable.AutoCaptureProgress = 0f;
                _markerChipText.Text = _markerOnProduct ? "Marker: Üstünde" : "Marker: Yanda";
                _markerChip.BackgroundColor = _markerOnProduct ? Color.FromArgb("#D90284C7") : Color.FromArgb("#B0334155");
                _statusHintLabel.Text = _markerOnProduct
                    ? "Mod: ArUco kutu üstünde (yeşil alan kart altını da kaplar)"
                    : "Mod: ArUco kutunun yanında (masada)";
                _overlayView.Invalidate();
                return Task.CompletedTask;
            });

        (_autoChip, _autoChipText) = MakeInteractivePill(
            "Oto: Kapalı",
            30,
            Color.FromArgb("#B0334155"),
            Color.FromArgb("#33FFFFFF"),
            () =>
            {
                _autoCaptureEnabled = !_autoCaptureEnabled;
                _stableFrames = 0;
                _overlayDrawable.AutoCaptureProgress = 0f;
                _autoChipText.Text = _autoCaptureEnabled ? "Oto: Açık" : "Oto: Kapalı";
                _autoChip.BackgroundColor = _autoCaptureEnabled ? Color.FromArgb("#D92563EB") : Color.FromArgb("#B0334155");
                _overlayView.Invalidate();
                return Task.CompletedTask;
            });

        (_clearTapChip, _) = MakeInteractivePill(
            "Sıfırla",
            30,
            Color.FromArgb("#CC9A3412"),
            Color.FromArgb("#55FB923C"),
            () =>
            {
                _tapNormX = null;
                _tapNormY = null;
                _overlayDrawable.TapNormX = null;
                _overlayDrawable.TapNormY = null;
                _clearTapChip.IsVisible = false;
                _stableFrames = 0;
                _smoother.Reset();
                _overlayView.Invalidate();
                return Task.CompletedTask;
            });
        _clearTapChip.IsVisible = false;

        var chipRow = new HorizontalStackLayout
        {
            Spacing = 8,
            HorizontalOptions = LayoutOptions.Center,
            Children = { _markerChip, _autoChip, _clearTapChip }
        };

        // Sol: Sistem Kamerası kapsülü
        var (sysCamPill, _) = MakeInteractivePill(
            "Sistem",
            36,
            Color.FromArgb("#B01E293B"),
            Color.FromArgb("#38FFFFFF"),
            async () =>
            {
                await CloseAsync(new CapturedImageResult(
                    Array.Empty<byte>(), "image/jpeg", "fallback.jpg",
                    ErrorMessage: null,
                    RequestSystemCameraFallback: true,
                    MarkerOnProduct: _markerOnProduct));
            });
        sysCamPill.HorizontalOptions = LayoutOptions.Start;
        sysCamPill.VerticalOptions = LayoutOptions.Center;

        // Orta: Gerçek iOS Deklanşör Halkası (68x68 dış beyaz halka + 54x54 iç dolgu)
        _shutterInner = new Border
        {
            WidthRequest = 54,
            HeightRequest = 54,
            BackgroundColor = Colors.White,
            StrokeThickness = 0,
            StrokeShape = new RoundRectangle { CornerRadius = 27 },
            HorizontalOptions = LayoutOptions.Center,
            VerticalOptions = LayoutOptions.Center,
            InputTransparent = true
        };

        _shutterOuter = new Border
        {
            WidthRequest = 68,
            HeightRequest = 68,
            BackgroundColor = Colors.Transparent,
            Stroke = Colors.White,
            StrokeThickness = 3.5,
            StrokeShape = new RoundRectangle { CornerRadius = 34 },
            HorizontalOptions = LayoutOptions.Center,
            VerticalOptions = LayoutOptions.Center,
            Content = _shutterInner
        };
        SemanticProperties.SetDescription(_shutterOuter, "Ölçüm fotoğrafı çeker");
        var shutterTap = new TapGestureRecognizer();
        shutterTap.Tapped += async (_, _) =>
        {
            UiComponents.TryHapticClick();
            try
            {
                await _shutterInner.ScaleToAsync(0.86, 45, Easing.CubicOut);
                await _shutterInner.ScaleToAsync(1.0, 65, Easing.CubicOut);
            }
            catch { _shutterInner.Scale = 1.0; }
            await CaptureNowAsync();
        };
        _shutterOuter.GestureRecognizers.Add(shutterTap);

        // Sağ: Durum göstergesi (deklanşörü tam ortada dengeler)
        _readyIndicatorText = new Label
        {
            Text = "Aranıyor",
            FontSize = 11.5,
            FontAttributes = FontAttributes.Bold,
            TextColor = Color.FromArgb("#94A3B8"),
            HorizontalOptions = LayoutOptions.End,
            VerticalOptions = LayoutOptions.Center
        };

        var shutterRow = new Grid
        {
            HeightRequest = 72,
            ColumnDefinitions =
            {
                new ColumnDefinition(GridLength.Star),
                new ColumnDefinition(GridLength.Auto),
                new ColumnDefinition(GridLength.Star)
            }
        };
        shutterRow.Add(sysCamPill, 0, 0);
        shutterRow.Add(_shutterOuter, 1, 0);
        shutterRow.Add(_readyIndicatorText, 2, 0);

        var bottomBar = new Border
        {
            BackgroundColor = Color.FromArgb("#B8090E1A"),
            StrokeThickness = 0,
            Padding = new Thickness(18, 10, 18, 18),
            VerticalOptions = LayoutOptions.End,
            Content = new VerticalStackLayout
            {
                Spacing = 10,
                Children = { _statusHintLabel, chipRow, shutterRow }
            }
        };

        Content = new Grid
        {
            Children = { _cameraView, _overlayView, topBar, bottomBar }
        };
    }

    public Task<CapturedImageResult?> WaitForResultAsync() => _tcs.Task;

    private async Task ToggleTorchAsync()
    {
        _torchRequested = !_torchRequested;
        _cameraView.CameraFlashMode = CameraFlashMode.Off;
        _cameraView.IsTorchOn = _torchRequested;
        bool ok = await CameraPreviewFrameGrabber.TrySetTorchAsync(_cameraView, _torchRequested);
        if (!ok && _torchRequested)
        {
            await Task.Delay(250);
            ok = await CameraPreviewFrameGrabber.TrySetTorchAsync(_cameraView, _torchRequested);
        }
        _flashPillText.Text = _torchRequested ? "⚡ Açık" : "⚡ Fener";
        _flashPill.BackgroundColor = _torchRequested ? UiComponents.Amber : Color.FromArgb("#A60F172A");
        if (!ok && _torchRequested)
        {
            _statusHintLabel.Text = "Fener açılıyor — kamera hazır değilse 1 sn sonra tekrar dokunun.";
        }
    }

    private static (Border Pill, Label Text) MakeStatusBadge(string text, Color bg)
    {
        var lbl = new Label
        {
            Text = text,
            FontSize = 10.5,
            FontAttributes = FontAttributes.Bold,
            TextColor = Colors.White
        };
        var pill = new Border
        {
            BackgroundColor = bg,
            StrokeThickness = 0,
            StrokeShape = new RoundRectangle { CornerRadius = 10 },
            Padding = new Thickness(8, 3),
            Content = lbl
        };
        return (pill, lbl);
    }

    private static Border MakeCircleIconPill(string glyph, double size, Color bg, Color stroke, Func<Task> onTap)
    {
        var border = new Border
        {
            WidthRequest = size,
            HeightRequest = size,
            BackgroundColor = bg,
            Stroke = stroke,
            StrokeThickness = 1,
            StrokeShape = new RoundRectangle { CornerRadius = size * 0.5 },
            VerticalOptions = LayoutOptions.Center,
            Content = new Label
            {
                Text = glyph,
                FontSize = 15,
                FontAttributes = FontAttributes.Bold,
                TextColor = Colors.White,
                HorizontalTextAlignment = TextAlignment.Center,
                VerticalTextAlignment = TextAlignment.Center
            }
        };
        var tap = new TapGestureRecognizer();
        tap.Tapped += async (_, _) =>
        {
            UiComponents.TryHapticClick();
            try
            {
                await border.ScaleToAsync(0.92, 45, Easing.CubicOut);
                await border.ScaleToAsync(1.0, 60, Easing.CubicOut);
            }
            catch { border.Scale = 1.0; }
            await onTap();
        };
        border.GestureRecognizers.Add(tap);
        return border;
    }

    private static (Border Pill, Label Text) MakeInteractivePill(
        string text,
        double height,
        Color bg,
        Color stroke,
        Func<Task> onTap)
    {
        var lbl = new Label
        {
            Text = text,
            FontSize = 11.5,
            FontAttributes = FontAttributes.Bold,
            TextColor = Colors.White,
            HorizontalTextAlignment = TextAlignment.Center,
            VerticalTextAlignment = TextAlignment.Center
        };
        var border = new Border
        {
            HeightRequest = height,
            BackgroundColor = bg,
            Stroke = stroke,
            StrokeThickness = 1,
            StrokeShape = new RoundRectangle { CornerRadius = height * 0.5 },
            Padding = new Thickness(12, 0),
            VerticalOptions = LayoutOptions.Center,
            Content = lbl
        };
        var tap = new TapGestureRecognizer();
        tap.Tapped += async (_, _) =>
        {
            UiComponents.TryHapticClick();
            try
            {
                await border.ScaleToAsync(0.95, 45, Easing.CubicOut);
                await border.ScaleToAsync(1.0, 60, Easing.CubicOut);
            }
            catch { border.Scale = 1.0; }
            await onTap();
        };
        border.GestureRecognizers.Add(tap);
        return (border, lbl);
    }

    private void OnOverlayTapped(object? sender, TouchEventArgs e)
    {
        if (_closed || _isCapturing || e.Touches.Length == 0) return;
        double w = _overlayView.Width;
        double h = _overlayView.Height;
        if (w <= 1 || h <= 1) return;

        var pt = e.Touches[0];
        if (pt.Y < 75 || pt.Y > h - 155) return;

        UiComponents.TryHapticClick();
        _tapNormX = Math.Clamp(pt.X / w, 0.02, 0.98);
        _tapNormY = Math.Clamp(pt.Y / h, 0.02, 0.98);
        _overlayDrawable.TapNormX = _tapNormX;
        _overlayDrawable.TapNormY = _tapNormY;
        _clearTapChip.IsVisible = true;
        _stableFrames = 0;
        _smoother.Reset();
        _overlayDrawable.AutoCaptureProgress = 0f;
        _statusHintLabel.Text = "Ürün hedeflendi — yeşil alan bu nesneye kilitleniyor...";
        _overlayView.Invalidate();
    }

    protected override async void OnAppearing()
    {
        base.OnAppearing();
#if ANDROID
        try
        {
            if (Microsoft.Maui.ApplicationModel.Platform.CurrentActivity is { } act)
                act.RequestedOrientation = Android.Content.PM.ScreenOrientation.Portrait;
        }
        catch { }
#endif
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

        _ = Task.Run(() => RunLiveDetectionLoopAsync(ct), ct);

        try
        {
            // Ardışık 2 kamera oturumu arasında Android CameraX donanım serbest bırakma penceresi
            var elapsedSinceCloseMs = (DateTime.UtcNow - _lastCameraClosedUtc).TotalMilliseconds;
            if (elapsedSinceCloseMs >= 0 && elapsedSinceCloseMs < MinCameraReopenCooldownMs)
            {
                int waitMs = (int)Math.Ceiling(MinCameraReopenCooldownMs - elapsedSinceCloseMs);
                await Task.Delay(waitMs, ct);
            }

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

                try
                {
                    await _cameraView.StartCameraPreview(ct);
                }
                catch (Exception firstEx) when (!ct.IsCancellationRequested && !_closed)
                {
                    _logger.Error("İlk kamera önizleme başlatma denemesi başarısız; yeniden deneniyor", firstEx);
                    await Task.Delay(350, ct);
                    if (ct.IsCancellationRequested || _closed) return;
                    await _cameraView.StartCameraPreview(ct);
                }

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
            _logger.Error("Canlı kamera önizleme başlatma uyarısı", ex);
        }
    }

    private async Task RunLiveDetectionLoopAsync(CancellationToken ct)
    {
        bool isSide = _stage == CameraCaptureStage.SideProfileView;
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
                var snap = await CameraPreviewFrameGrabber.GrabPreviewJpegAsync(_cameraView, maxEdgePx: 720, jpegQuality: 76);
                if (snap == null || snap.JpegBytes.Length == 0)
                {
                    await Task.Delay(220, ct);
                    continue;
                }

                _lastPreviewAspect = snap.AspectRatio;
                using var reqCts = CancellationTokenSource.CreateLinkedTokenSource(ct);
                reqCts.CancelAfter(TimeSpan.FromSeconds(3));

                var rawDet = await _apiService.LiveDetectFrameAsync(
                    snap.JpegBytes,
                    isSideView: isSide,
                    tapX: _tapNormX,
                    tapY: _tapNormY,
                    markerOnProduct: _markerOnProduct,
                    expectedHorizCm1: isSide ? _expectedHorizCm1 : null,
                    expectedHorizCm2: isSide ? _expectedHorizCm2 : null,
                    ct: reqCts.Token);

                if (ct.IsCancellationRequested || _closed || _isCapturing)
                    break;

                if (rawDet != null)
                {
                    var det = _smoother.Filter(rawDet, isSide);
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
                try { await Task.Delay(400, ct); } catch (OperationCanceledException) { break; }
            }

            try { await Task.Delay(80, ct); } catch (OperationCanceledException) { break; }
        }
    }

    private bool EvaluateStability(LiveDetectResponseDto det)
    {
        if (!_autoCaptureEnabled || !det.MarkerDetected || !det.ProductDetected || det.Confidence < 0.50 || det.ProductQuadNorm is not { Count: >= 8 })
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
            _arucoPillText.Text = $"ArUco #{det.MarkerId ?? 0} ✓";
            _arucoPill.BackgroundColor = Color.FromArgb("#CC0284C7");
        }
        else
        {
            _arucoPillText.Text = "ArUco ✗";
            _arucoPill.BackgroundColor = Color.FromArgb("#99334155");
        }

        if (det.ProductDetected)
        {
            _productPillText.Text = "Ürün ✓";
            _productPill.BackgroundColor = Color.FromArgb("#CC059669");
        }
        else
        {
            _productPillText.Text = "Ürün ✗";
            _productPill.BackgroundColor = Color.FromArgb("#99334155");
        }

        if (det.ProductDetected && det.EstimatedPrimaryCm.HasValue)
        {
            _lastEstimatedPrimaryCm = det.EstimatedPrimaryCm;
            _lastEstimatedSecondaryCm = det.EstimatedSecondaryCm;
            bool isSide = _stage == CameraCaptureStage.SideProfileView;
            _dimsPillText.Text = isSide
                ? $"H≈{det.EstimatedPrimaryCm.Value:0.0} cm"
                : det.EstimatedSecondaryCm.HasValue
                    ? $"{det.EstimatedPrimaryCm.Value:0.0}×{det.EstimatedSecondaryCm.Value:0.0}"
                    : $"{det.EstimatedPrimaryCm.Value:0.0} cm";
            _dimsPill.IsVisible = true;
        }
        else
        {
            _dimsPill.IsVisible = false;
        }

        bool ready = det.MarkerDetected && det.ProductDetected;
        if (!_isCapturing)
        {
            _shutterInner.BackgroundColor = ready ? Color.FromArgb("#10B981") : Colors.White;
            _shutterOuter.Stroke = ready ? Color.FromArgb("#34D399") : Colors.White;
            _readyIndicatorText.Text = ready ? "Hazır ✓" : "Aranıyor";
            _readyIndicatorText.TextColor = ready ? Color.FromArgb("#34D399") : Color.FromArgb("#94A3B8");
        }

        if (!string.IsNullOrWhiteSpace(det.StatusHint))
        {
            _statusHintLabel.Text = _autoCaptureEnabled && ready
                ? $"{det.StatusHint} • Oto ({_stableFrames}/{RequiredStableFrames})"
                : det.StatusHint;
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
        _shutterInner.BackgroundColor = Color.FromArgb("#94A3B8");
        _readyIndicatorText.Text = "Çekiliyor";
        _readyIndicatorText.TextColor = Colors.White;

        try
        {
            using var captureCts = new CancellationTokenSource(TimeSpan.FromSeconds(10));
            await _cameraView.CaptureImage(captureCts.Token);
        }
        catch (Exception ex)
        {
            _isCapturing = false;
            _shutterInner.BackgroundColor = Colors.White;
            _readyIndicatorText.Text = "Tekrar";
            _logger.Error("Canlı kamera çekim hatası", ex);
            await DisplayAlertAsync(
                "Kamera Hatası",
                $"Fotoğraf çekilemedi: {ex.Message}\n'Sistem' butonunu deneyebilirsiniz.",
                "Tamam");
        }
    }

    private async Task CloseAsync(CapturedImageResult? result)
    {
        if (_closed) return;
        _closed = true;
        _lifecycleCts?.Cancel();
        _cameraView.MediaCaptured -= OnMediaCaptured;

        try
        {
            await StopCameraOnMainThreadAsync(disconnect: true);
            _lastCameraClosedUtc = DateTime.UtcNow;

            await MainThread.InvokeOnMainThreadAsync(async () =>
            {
                if (Navigation.ModalStack.Count > 0 && ReferenceEquals(Navigation.ModalStack[^1], this))
                    await Navigation.PopModalAsync();
            });
        }
        catch (Exception ex)
        {
            _logger.Error("Kamera modal kapatma uyarısı", ex);
        }
        finally
        {
            // Modal tamamen kapandıktan ve kamera serbest bırakıldıktan sonra çağıran akışı devam ettir
            _tcs.TrySetResult(result);
        }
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
                MarkerOnProduct: _markerOnProduct,
                EstimatedPrimaryCm: _lastEstimatedPrimaryCm,
                EstimatedSecondaryCm: _lastEstimatedSecondaryCm));
        }
        catch (Exception ex)
        {
            _logger.Error("MediaCaptured okuma hatası", ex);
            await CloseAsync(new CapturedImageResult(Array.Empty<byte>(), "image/jpeg", "capture.jpg", ex.Message));
        }
    }

    /// <summary>
    /// Seçenek 1 — Zamansal EMA yumuşatma + tek karelik zıplama reddi (hysteresis)
    /// + 2 kareye kadar titreme önleyici tutma (hold-through).
    /// </summary>
    private sealed class LiveOverlaySmoother
    {
        private double[]? _smoothMarkerQuad;
        private int? _lastMarkerId;
        private int _markerMissCount;

        private double[]? _smoothProductQuad;
        private double? _smoothPrimaryCm;
        private double? _smoothSecondaryCm;
        private double _smoothConfidence;
        private string _lastStatusHint = string.Empty;
        private string? _lastMethod;
        private double? _lastPpm;
        private int _productMissCount;

        private double[]? _pendingProductQuad;
        private double? _pendingPrimaryCm;

        public void Reset()
        {
            _smoothMarkerQuad = null;
            _lastMarkerId = null;
            _markerMissCount = 0;
            _smoothProductQuad = null;
            _smoothPrimaryCm = null;
            _smoothSecondaryCm = null;
            _smoothConfidence = 0;
            _lastStatusHint = string.Empty;
            _lastMethod = null;
            _lastPpm = null;
            _productMissCount = 0;
            _pendingProductQuad = null;
            _pendingPrimaryCm = null;
        }

        public LiveDetectResponseDto Filter(LiveDetectResponseDto raw, bool isSideView)
        {
            // 1. ArUco marker (mavi) yumuşatma
            if (raw.MarkerDetected && raw.MarkerQuadNorm is { Count: 8 })
            {
                _markerMissCount = 0;
                _lastMarkerId = raw.MarkerId;
                var rawM = ToArray8(raw.MarkerQuadNorm);
                if (_smoothMarkerQuad != null && CenterDist(_smoothMarkerQuad, rawM) < 0.18)
                {
                    BlendInPlace(_smoothMarkerQuad, rawM, alpha: 0.55);
                }
                else
                {
                    _smoothMarkerQuad = rawM;
                }
            }
            else
            {
                _markerMissCount++;
                if (_markerMissCount > 1)
                {
                    _smoothMarkerQuad = null;
                    _smoothProductQuad = null;
                    _pendingProductQuad = null;
                    _productMissCount = 0;
                }
            }

            // 2. Ürün (yeşil) yumuşatma + tek karelik sıçrama reddi
            bool acceptedFreshProduct = false;
            if (_smoothMarkerQuad != null && raw.ProductDetected && raw.ProductQuadNorm is { Count: 8 })
            {
                _productMissCount = 0;
                var rawP = ToArray8(raw.ProductQuadNorm);

                if (_smoothProductQuad == null)
                {
                    _smoothProductQuad = rawP;
                    _smoothPrimaryCm = raw.EstimatedPrimaryCm;
                    _smoothSecondaryCm = raw.EstimatedSecondaryCm;
                    _smoothConfidence = raw.Confidence;
                    _lastStatusHint = raw.StatusHint;
                    _lastMethod = raw.Method;
                    _lastPpm = raw.Ppm;
                    _pendingProductQuad = null;
                    acceptedFreshProduct = true;
                }
                else if (IsBigJump(_smoothProductQuad, rawP, _smoothPrimaryCm, raw.EstimatedPrimaryCm))
                {
                    // Tek karelik büyük sıçrama: hemen ekrana yansıtma, 2. ardışık kare onayını bekle!
                    if (_pendingProductQuad != null &&
                        !IsBigJump(_pendingProductQuad, rawP, _pendingPrimaryCm, raw.EstimatedPrimaryCm))
                    {
                        BlendInPlace(_smoothProductQuad, rawP, alpha: 0.72);
                        _smoothPrimaryCm = BlendNullable(_smoothPrimaryCm, raw.EstimatedPrimaryCm, 0.70);
                        _smoothSecondaryCm = BlendNullable(_smoothSecondaryCm, raw.EstimatedSecondaryCm, 0.70);
                        _smoothConfidence = raw.Confidence;
                        _lastStatusHint = raw.StatusHint;
                        _lastMethod = raw.Method;
                        _lastPpm = raw.Ppm;
                        _pendingProductQuad = null;
                        acceptedFreshProduct = true;
                    }
                    else
                    {
                        _pendingProductQuad = rawP;
                        _pendingPrimaryCm = raw.EstimatedPrimaryCm;
                    }
                }
                else
                {
                    // Normal sürekli takip: akıcı EMA yumuşatma
                    _pendingProductQuad = null;
                    BlendInPlace(_smoothProductQuad, rawP, alpha: 0.42);
                    _smoothPrimaryCm = BlendNullable(_smoothPrimaryCm, raw.EstimatedPrimaryCm, 0.38);
                    _smoothSecondaryCm = BlendNullable(_smoothSecondaryCm, raw.EstimatedSecondaryCm, 0.38);
                    _smoothConfidence = _smoothConfidence * 0.5 + raw.Confidence * 0.5;
                    _lastStatusHint = raw.StatusHint;
                    _lastMethod = raw.Method;
                    _lastPpm = raw.Ppm;
                    acceptedFreshProduct = true;
                }
            }
            else
            {
                _productMissCount++;
                _pendingProductQuad = null;
                if (_productMissCount > 2 || _smoothMarkerQuad == null)
                {
                    _smoothProductQuad = null;
                    _smoothPrimaryCm = null;
                    _smoothSecondaryCm = null;
                }
            }

            bool hasMarker = _smoothMarkerQuad != null;
            bool hasProduct = hasMarker && _smoothProductQuad != null;
            List<double>? outProductQuad = hasProduct ? new List<double>(_smoothProductQuad!) : null;

            List<double>? outPolygon = null;
            if (hasProduct)
            {
                // Yan çekimde her zaman ArUco-kilitli net dikdörtgeni çiz; üst çekimde zıplama/tutma anında yumuşak kutuyu koru
                outPolygon = (!isSideView && acceptedFreshProduct && raw.ProductPolygonNorm is { Count: >= 6 })
                    ? raw.ProductPolygonNorm
                    : outProductQuad;
            }

            string hint = hasProduct
                ? (string.IsNullOrWhiteSpace(_lastStatusHint) ? raw.StatusHint : _lastStatusHint)
                : raw.StatusHint;

            return new LiveDetectResponseDto
            {
                MarkerDetected = hasMarker,
                MarkerId = hasMarker ? _lastMarkerId : null,
                MarkerQuadNorm = hasMarker ? new List<double>(_smoothMarkerQuad!) : null,
                ProductDetected = hasProduct,
                ProductQuadNorm = outProductQuad,
                ProductPolygonNorm = outPolygon,
                EstimatedPrimaryCm = hasProduct ? _smoothPrimaryCm : null,
                EstimatedSecondaryCm = hasProduct ? _smoothSecondaryCm : null,
                Ppm = hasProduct ? _lastPpm : raw.Ppm,
                Confidence = hasProduct ? _smoothConfidence : raw.Confidence,
                Method = hasProduct ? _lastMethod : raw.Method,
                StatusHint = hint
            };
        }

        private static double[] ToArray8(IReadOnlyList<double> src) =>
            new[] { src[0], src[1], src[2], src[3], src[4], src[5], src[6], src[7] };

        private static void BlendInPlace(double[] cur, double[] next, double alpha)
        {
            double inv = 1.0 - alpha;
            for (int i = 0; i < 8; i++)
                cur[i] = cur[i] * inv + next[i] * alpha;
        }

        private static double? BlendNullable(double? cur, double? next, double alpha)
        {
            if (!next.HasValue) return cur;
            if (!cur.HasValue) return next;
            return Math.Round(cur.Value * (1.0 - alpha) + next.Value * alpha, 1);
        }

        private static double CenterDist(double[] a, double[] b)
        {
            double acx = (a[0] + a[2] + a[4] + a[6]) * 0.25;
            double acy = (a[1] + a[3] + a[5] + a[7]) * 0.25;
            double bcx = (b[0] + b[2] + b[4] + b[6]) * 0.25;
            double bcy = (b[1] + b[3] + b[5] + b[7]) * 0.25;
            double dx = acx - bcx;
            double dy = acy - bcy;
            return Math.Sqrt(dx * dx + dy * dy);
        }

        private static double QuadArea(double[] q)
        {
            double s = 0;
            for (int i = 0; i < 4; i++)
            {
                int j = (i + 1) % 4;
                s += q[i * 2] * q[j * 2 + 1] - q[j * 2] * q[i * 2 + 1];
            }
            return Math.Abs(s) * 0.5;
        }

        private static bool IsBigJump(double[] a, double[] b, double? dimA, double? dimB)
        {
            if (CenterDist(a, b) >= 0.11)
                return true;

            double areaA = Math.Max(1e-5, QuadArea(a));
            double areaB = Math.Max(1e-5, QuadArea(b));
            double ratio = areaB / areaA;
            if (ratio < 0.62 || ratio > 1.62)
                return true;

            if (dimA.HasValue && dimB.HasValue && dimA.Value > 0.5)
            {
                if (Math.Abs(dimB.Value - dimA.Value) / dimA.Value > 0.26)
                    return true;
            }

            return false;
        }
    }
}
