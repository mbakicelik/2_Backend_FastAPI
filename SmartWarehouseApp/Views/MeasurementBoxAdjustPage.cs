using System;
using System.IO;
using System.Threading.Tasks;
using Microsoft.Maui.Controls;
using Microsoft.Maui.Controls.Shapes;
using Microsoft.Maui.Graphics;

namespace SmartWarehouse.Client.Views;

public sealed record AdjustedBoxResult(
    double X0,
    double Y0,
    double X1,
    double Y1,
    decimal PrimaryCm,
    decimal SecondaryCm);

/// <summary>
/// Rektifiye görüntü üzerinde 4 köşesi parmakla sürüklenebilen yeşil ölçüm kutusu düzenleyicisi.
/// Görüntü ArUco homografisiyle düzeltilmiş ve piksel/mm (ppm) katsayısı sabit olduğu için
/// parmak hareketi anında milimetrik santimetre (cm) hesabını canlı günceller.
/// </summary>
public class MeasurementBoxAdjustPage : ContentPage
{
    private readonly bool _isTopView;
    private readonly int _rectW;
    private readonly int _rectH;
    private readonly double _ppm;
    private readonly CropOverlayDrawable _drawable;
    private readonly GraphicsView _overlayView;
    private readonly Label _liveDimsLabel;
    private readonly TaskCompletionSource<AdjustedBoxResult?> _tcs = new();

    private enum DragHandle { None, TopLeft, TopRight, BottomRight, BottomLeft, Move }
    private DragHandle _activeHandle = DragHandle.None;
    private PointF _lastTouch;

    public MeasurementBoxAdjustPage(
        bool isTopView,
        byte[] rectifiedJpegBytes,
        int rectifiedWidthPx,
        int rectifiedHeightPx,
        double ppm,
        double[] initialBoxNorm)
    {
        _isTopView = isTopView;
        _rectW = Math.Max(1, rectifiedWidthPx);
        _rectH = Math.Max(1, rectifiedHeightPx);
        _ppm = Math.Max(0.01, ppm);

        Title = isTopView ? "Üst Ölçüm Kutusunu Düzelt" : "Yan Ölçüm Kutusunu Düzelt";
        BackgroundColor = Color.FromArgb("#0B1120");

        double x0 = initialBoxNorm.Length >= 4 ? Math.Clamp(initialBoxNorm[0], 0.02, 0.90) : 0.25;
        double y0 = initialBoxNorm.Length >= 4 ? Math.Clamp(initialBoxNorm[1], 0.02, 0.90) : 0.20;
        double x1 = initialBoxNorm.Length >= 4 ? Math.Clamp(initialBoxNorm[2], x0 + 0.05, 0.98) : 0.75;
        double y1 = initialBoxNorm.Length >= 4 ? Math.Clamp(initialBoxNorm[3], y0 + 0.05, 0.98) : 0.80;

        _drawable = new CropOverlayDrawable(_rectW, _rectH, (float)x0, (float)y0, (float)x1, (float)y1);

        var imgBytesCopy = (byte[])rectifiedJpegBytes.Clone();
        var bgImage = new Image
        {
            Source = ImageSource.FromStream(() => new MemoryStream(imgBytesCopy)),
            Aspect = Aspect.AspectFit,
            HorizontalOptions = LayoutOptions.Fill,
            VerticalOptions = LayoutOptions.Fill
        };

        _overlayView = new GraphicsView
        {
            Drawable = _drawable,
            HorizontalOptions = LayoutOptions.Fill,
            VerticalOptions = LayoutOptions.Fill
        };
        _overlayView.StartInteraction += OnStartInteraction;
        _overlayView.DragInteraction += OnDragInteraction;
        _overlayView.EndInteraction += (_, _) => _activeHandle = DragHandle.None;

        var titleLbl = new Label
        {
            Text = isTopView ? "Üst Görsel — Ürünü Yeşil Kutuyla Sarın" : "Yan Profil — Ürünü Yeşil Kutuyla Sarın",
            FontSize = 15,
            FontAttributes = FontAttributes.Bold,
            TextColor = Colors.White,
            HorizontalTextAlignment = TextAlignment.Center
        };

        _liveDimsLabel = new Label
        {
            FontSize = 16,
            FontAttributes = FontAttributes.Bold,
            TextColor = Color.FromArgb("#34D399"),
            HorizontalTextAlignment = TextAlignment.Center
        };
        UpdateLiveLabel();

        var hintLbl = new Label
        {
            Text = "Köşe noktalarını ürünün kenarlarına sürükleyin (Mavi: ArUco, Yeşil: Ürün)",
            FontSize = 11,
            TextColor = Color.FromArgb("#94A3B8"),
            HorizontalTextAlignment = TextAlignment.Center
        };

        var header = new Border
        {
            BackgroundColor = Color.FromArgb("#1E293B"),
            StrokeThickness = 0,
            Padding = new Thickness(14, 12),
            Content = new VerticalStackLayout
            {
                Spacing = 4,
                Children = { titleLbl, _liveDimsLabel, hintLbl }
            }
        };

        var canvasGrid = new Grid
        {
            Margin = new Thickness(8),
            Children = { bgImage, _overlayView }
        };

        var cancelBtn = UiComponents.StyledButton("İptal", Color.FromArgb("#334155"), height: 46, fontSize: 14);
        cancelBtn.Clicked += async (_, _) =>
        {
            _tcs.TrySetResult(null);
            await Navigation.PopModalAsync();
        };

        var applyBtn = UiComponents.StyledButton("Bu Kutuyu Onayla", UiComponents.Emerald, height: 46, fontSize: 14);
        applyBtn.Clicked += async (_, _) =>
        {
            var (p, s) = ComputeCurrentCm();
            _tcs.TrySetResult(new AdjustedBoxResult(_drawable.X0, _drawable.Y0, _drawable.X1, _drawable.Y1, p, s));
            await Navigation.PopModalAsync();
        };

        var footer = new Border
        {
            BackgroundColor = Color.FromArgb("#1E293B"),
            StrokeThickness = 0,
            Padding = new Thickness(14, 12),
            Content = UiComponents.TwoColGrid(cancelBtn, applyBtn, spacing: 10)
        };

        var root = new Grid
        {
            RowDefinitions =
            {
                new RowDefinition(GridLength.Auto),
                new RowDefinition(GridLength.Star),
                new RowDefinition(GridLength.Auto)
            }
        };
        root.Add(header, 0, 0);
        root.Add(canvasGrid, 0, 1);
        root.Add(footer, 0, 2);

        Content = root;
    }

    public Task<AdjustedBoxResult?> WaitForResultAsync() => _tcs.Task;

    protected override bool OnBackButtonPressed()
    {
        _tcs.TrySetResult(null);
        return base.OnBackButtonPressed();
    }

    private (decimal PrimaryCm, decimal SecondaryCm) ComputeCurrentCm()
    {
        double boxWPx = Math.Max(1.0, (_drawable.X1 - _drawable.X0) * _rectW);
        double boxHPx = Math.Max(1.0, (_drawable.Y1 - _drawable.Y0) * _rectH);
        double wCm = (boxWPx / _ppm) / 10.0;
        double hCm = (boxHPx / _ppm) / 10.0;

        if (_isTopView)
        {
            decimal shortCm = Math.Round((decimal)Math.Min(wCm, hCm), 2);
            decimal longCm = Math.Round((decimal)Math.Max(wCm, hCm), 2);
            return (shortCm, longCm);
        }
        else
        {
            decimal heightCm = Math.Round((decimal)hCm, 2);
            decimal horizCm = Math.Round((decimal)wCm, 2);
            return (heightCm, horizCm);
        }
    }

    private void UpdateLiveLabel()
    {
        var (p, s) = ComputeCurrentCm();
        _liveDimsLabel.Text = _isTopView
            ? $"Genişlik: {p:0.0} cm  •  Uzunluk: {s:0.0} cm"
            : $"Yükseklik: {p:0.0} cm  •  Yatay: {s:0.0} cm";
    }

    private void OnStartInteraction(object? sender, TouchEventArgs e)
    {
        if (e.Touches.Length == 0) return;
        var pt = e.Touches[0];
        _lastTouch = pt;

        var imgRect = _drawable.LastImageRect;
        if (imgRect.Width <= 1 || imgRect.Height <= 1) return;

        var box = _drawable.GetBoxScreenRect(imgRect);
        const float hitR = 40f;

        if (Dist(pt, new PointF(box.Left, box.Top)) <= hitR) _activeHandle = DragHandle.TopLeft;
        else if (Dist(pt, new PointF(box.Right, box.Top)) <= hitR) _activeHandle = DragHandle.TopRight;
        else if (Dist(pt, new PointF(box.Right, box.Bottom)) <= hitR) _activeHandle = DragHandle.BottomRight;
        else if (Dist(pt, new PointF(box.Left, box.Bottom)) <= hitR) _activeHandle = DragHandle.BottomLeft;
        else if (box.Contains(pt)) _activeHandle = DragHandle.Move;
        else _activeHandle = DragHandle.None;
    }

    private void OnDragInteraction(object? sender, TouchEventArgs e)
    {
        if (_activeHandle == DragHandle.None || e.Touches.Length == 0) return;
        var pt = e.Touches[0];
        var imgRect = _drawable.LastImageRect;
        if (imgRect.Width <= 1 || imgRect.Height <= 1) return;

        float dx = (pt.X - _lastTouch.X) / imgRect.Width;
        float dy = (pt.Y - _lastTouch.Y) / imgRect.Height;
        _lastTouch = pt;

        const float minSize = 0.03f;
        switch (_activeHandle)
        {
            case DragHandle.TopLeft:
                _drawable.X0 = Math.Clamp(_drawable.X0 + dx, 0f, _drawable.X1 - minSize);
                _drawable.Y0 = Math.Clamp(_drawable.Y0 + dy, 0f, _drawable.Y1 - minSize);
                break;
            case DragHandle.TopRight:
                _drawable.X1 = Math.Clamp(_drawable.X1 + dx, _drawable.X0 + minSize, 1f);
                _drawable.Y0 = Math.Clamp(_drawable.Y0 + dy, 0f, _drawable.Y1 - minSize);
                break;
            case DragHandle.BottomRight:
                _drawable.X1 = Math.Clamp(_drawable.X1 + dx, _drawable.X0 + minSize, 1f);
                _drawable.Y1 = Math.Clamp(_drawable.Y1 + dy, _drawable.Y0 + minSize, 1f);
                break;
            case DragHandle.BottomLeft:
                _drawable.X0 = Math.Clamp(_drawable.X0 + dx, 0f, _drawable.X1 - minSize);
                _drawable.Y1 = Math.Clamp(_drawable.Y1 + dy, _drawable.Y0 + minSize, 1f);
                break;
            case DragHandle.Move:
                float w = _drawable.X1 - _drawable.X0;
                float h = _drawable.Y1 - _drawable.Y0;
                float nx0 = Math.Clamp(_drawable.X0 + dx, 0f, 1f - w);
                float ny0 = Math.Clamp(_drawable.Y0 + dy, 0f, 1f - h);
                _drawable.X0 = nx0;
                _drawable.Y0 = ny0;
                _drawable.X1 = nx0 + w;
                _drawable.Y1 = ny0 + h;
                break;
        }

        UpdateLiveLabel();
        _overlayView.Invalidate();
    }

    private static float Dist(PointF a, PointF b)
    {
        float dx = a.X - b.X;
        float dy = a.Y - b.Y;
        return MathF.Sqrt(dx * dx + dy * dy);
    }

    private sealed class CropOverlayDrawable : IDrawable
    {
        private readonly float _imgAspect;
        public float X0 { get; set; }
        public float Y0 { get; set; }
        public float X1 { get; set; }
        public float Y1 { get; set; }
        public RectF LastImageRect { get; private set; }

        public CropOverlayDrawable(int rectW, int rectH, float x0, float y0, float x1, float y1)
        {
            _imgAspect = rectW / (float)Math.Max(1, rectH);
            X0 = x0;
            Y0 = y0;
            X1 = x1;
            Y1 = y1;
        }

        public RectF GetBoxScreenRect(RectF imgRect) => new(
            imgRect.X + X0 * imgRect.Width,
            imgRect.Y + Y0 * imgRect.Height,
            (X1 - X0) * imgRect.Width,
            (Y1 - Y0) * imgRect.Height);

        public void Draw(ICanvas canvas, RectF dirtyRect)
        {
            canvas.SaveState();

            float viewAspect = dirtyRect.Width / Math.Max(1f, dirtyRect.Height);
            float drawW, drawH, drawX, drawY;
            if (_imgAspect > viewAspect)
            {
                drawW = dirtyRect.Width;
                drawH = drawW / _imgAspect;
                drawX = dirtyRect.X;
                drawY = dirtyRect.Y + (dirtyRect.Height - drawH) * 0.5f;
            }
            else
            {
                drawH = dirtyRect.Height;
                drawW = drawH * _imgAspect;
                drawX = dirtyRect.X + (dirtyRect.Width - drawW) * 0.5f;
                drawY = dirtyRect.Y;
            }

            LastImageRect = new RectF(drawX, drawY, drawW, drawH);
            var box = GetBoxScreenRect(LastImageRect);

            // Seçim dışını hafifçe karart
            canvas.FillColor = Color.FromArgb("#88000000");
            canvas.FillRectangle(drawX, drawY, drawW, Math.Max(0, box.Top - drawY));
            canvas.FillRectangle(drawX, box.Bottom, drawW, Math.Max(0, (drawY + drawH) - box.Bottom));
            canvas.FillRectangle(drawX, box.Top, Math.Max(0, box.Left - drawX), box.Height);
            canvas.FillRectangle(box.Right, box.Top, Math.Max(0, (drawX + drawW) - box.Right), box.Height);

            // Yeşil seçim çerçevesi
            canvas.StrokeColor = Color.FromArgb("#22C55E");
            canvas.StrokeSize = 3f;
            canvas.DrawRectangle(box);

            // İnce iç kılavuz çizgileri
            canvas.StrokeColor = Color.FromArgb("#6622C55E");
            canvas.StrokeSize = 1f;
            canvas.DrawLine(box.Left + box.Width / 2f, box.Top, box.Left + box.Width / 2f, box.Bottom);
            canvas.DrawLine(box.Left, box.Top + box.Height / 2f, box.Right, box.Top + box.Height / 2f);

            // 4 büyük dokunmatik köşe tutamacı
            PointF[] corners =
            {
                new(box.Left, box.Top),
                new(box.Right, box.Top),
                new(box.Right, box.Bottom),
                new(box.Left, box.Bottom)
            };
            foreach (var c in corners)
            {
                canvas.FillColor = Colors.White;
                canvas.FillCircle(c, 11f);
                canvas.StrokeColor = Color.FromArgb("#16A34A");
                canvas.StrokeSize = 3f;
                canvas.DrawCircle(c, 11f);
            }

            canvas.RestoreState();
        }
    }
}
