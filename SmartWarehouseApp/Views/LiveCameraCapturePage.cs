using System;
using System.IO;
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
/// </summary>
public class LiveCameraCapturePage : ContentPage
{
    private readonly CameraView _cameraView;
    private readonly TaskCompletionSource<CapturedImageResult?> _tcs = new();
    private readonly IFileLoggerService _logger;

    public LiveCameraCapturePage(CameraCaptureStage stage, IFileLoggerService logger)
    {
        _logger = logger;
        Title = stage == CameraCaptureStage.TopDownView ? "Üst Görsel Çekimi" : "Yan Profil Çekimi";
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

        var cancelBtn = UiComponents.StyledButton("İptal", Color.FromArgb("#CC1E293B"), height: 38, fontSize: 13);
        cancelBtn.WidthRequest = 84;
        cancelBtn.Clicked += async (_, _) =>
        {
            _tcs.TrySetResult(null);
            await Navigation.PopModalAsync();
        };

        var headerTitle = new Label
        {
            Text = stage == CameraCaptureStage.TopDownView ? "1. Üst Görsel (Kuşbakışı)" : "2. Yan Profil Görseli",
            TextColor = Colors.White,
            FontSize = 15,
            FontAttributes = FontAttributes.Bold,
            VerticalOptions = LayoutOptions.Center,
            HorizontalTextAlignment = TextAlignment.Center
        };

        var topBarGrid = new Grid
        {
            ColumnSpacing = 8,
            ColumnDefinitions =
            {
                new ColumnDefinition(GridLength.Auto),
                new ColumnDefinition(GridLength.Star),
                new ColumnDefinition(new GridLength(84))
            }
        };
        topBarGrid.Add(cancelBtn, 0, 0);
        topBarGrid.Add(headerTitle, 1, 0);

        var topBar = new Border
        {
            BackgroundColor = Color.FromArgb("#AA0F172A"),
            StrokeThickness = 0,
            Padding = new Thickness(12, 14),
            VerticalOptions = LayoutOptions.Start,
            Content = topBarGrid
        };

        var captureBtn = UiComponents.StyledButton("Fotoğraf Çek", UiComponents.Emerald, height: 52, fontSize: 15);
        captureBtn.CornerRadius = 26;
        captureBtn.Margin = new Thickness(24, 0, 24, 28);
        captureBtn.VerticalOptions = LayoutOptions.End;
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

        Content = new Grid
        {
            Children = { _cameraView, overlay, topBar, captureBtn }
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
