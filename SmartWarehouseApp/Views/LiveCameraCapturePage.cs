using System;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using CommunityToolkit.Maui.Views;
using Microsoft.Maui.ApplicationModel;
using Microsoft.Maui.Controls;
using Microsoft.Maui.Graphics;
using SmartWarehouse.Client.Services;

namespace SmartWarehouse.Client.Views;

/// <summary>
/// P1-5: CommunityToolkit.Maui.Camera üzerinde canlı kamera önizlemesi + ArUcoMarkerOverlayDrawable bindirmesi.
/// </summary>
public class LiveCameraCapturePage : ContentPage
{
    private readonly CameraView _cameraView;
    private readonly TaskCompletionSource<CapturedImageResult?> _tcs = new();
    private readonly IFileLoggerService _logger;

    public LiveCameraCapturePage(CameraCaptureStage stage, IFileLoggerService logger)
    {
        _logger = logger;
        Title = stage == CameraCaptureStage.TopDownView ? "Canlı Çekim — Üst Görsel" : "Canlı Çekim — Yan Görsel";
        BackgroundColor = Colors.Black;

        _cameraView = new CameraView
        {
            HorizontalOptions = LayoutOptions.Fill,
            VerticalOptions = LayoutOptions.Fill
        };
        _cameraView.MediaCaptured += OnMediaCaptured;

        var overlay = new GraphicsView
        {
            Drawable = new ArUcoMarkerOverlayDrawable { CurrentStage = stage, IsQualityReady = true },
            InputTransparent = true,
            HorizontalOptions = LayoutOptions.Fill,
            VerticalOptions = LayoutOptions.Fill
        };

        var captureBtn = new Button
        {
            Text = "Fotoğraf Çek",
            BackgroundColor = Color.FromArgb("#10B981"),
            TextColor = Colors.White,
            FontAttributes = FontAttributes.Bold,
            Margin = new Thickness(20, 0, 20, 24),
            VerticalOptions = LayoutOptions.End
        };
        SemanticProperties.SetDescription(captureBtn, "Canlı kamera önizlemesinden ölçüm fotoğrafı çeker");
        captureBtn.Clicked += async (_, _) =>
        {
            try
            {
                await _cameraView.CaptureImage(CancellationToken.None);
            }
            catch (Exception ex)
            {
                _logger.Error("Canlı kamera çekim hatası", ex);
                await DisplayAlertAsync("Kamera Hatası", ex.Message, "Tamam");
            }
        };

        var cancelBtn = new Button
        {
            Text = "İptal",
            BackgroundColor = Color.FromArgb("#334155"),
            TextColor = Colors.White,
            Margin = new Thickness(16, 16, 0, 0),
            HorizontalOptions = LayoutOptions.Start,
            VerticalOptions = LayoutOptions.Start
        };
        cancelBtn.Clicked += async (_, _) =>
        {
            _tcs.TrySetResult(null);
            await Navigation.PopModalAsync();
        };

        Content = new Grid
        {
            Children = { _cameraView, overlay, cancelBtn, captureBtn }
        };
    }

    public Task<CapturedImageResult?> WaitForResultAsync() => _tcs.Task;

    private async void OnMediaCaptured(object? sender, MediaCapturedEventArgs e)
    {
        try
        {
            using var ms = new MemoryStream();
            await e.Media.CopyToAsync(ms);
            var bytes = ms.ToArray();
            var (contentType, fileName) = CameraMediaHelper.DetectContentType(bytes, "live_capture.jpg");
            _tcs.TrySetResult(new CapturedImageResult(bytes, contentType, fileName));
            await MainThread.InvokeOnMainThreadAsync(() => Navigation.PopModalAsync());
        }
        catch (Exception ex)
        {
            _logger.Error("MediaCaptured okuma hatası", ex);
            _tcs.TrySetResult(new CapturedImageResult(Array.Empty<byte>(), "image/jpeg", "capture.jpg", ex.Message));
            await MainThread.InvokeOnMainThreadAsync(() => Navigation.PopModalAsync());
        }
    }
}
