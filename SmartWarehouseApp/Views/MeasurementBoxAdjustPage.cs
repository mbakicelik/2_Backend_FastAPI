using System;
using System.Collections.Generic;
using System.IO;
using System.Threading.Tasks;
using Microsoft.Maui.Controls;
using Microsoft.Maui.Controls.Shapes;
using Microsoft.Maui.Graphics;

namespace SmartWarehouse.Client.Views;

public sealed record AdjustedBoxResult(
    double[] QuadNorm,
    decimal PrimaryCm,
    decimal SecondaryCm);

/// <summary>
/// Rektifiye görüntü üzerinde 4 köşesi BİRBİRİNDEN TAMAMEN BAĞIMSIZ sürüklenebilen
/// serbest dörtgen ölçüm düzenleyicisi. Eğik/döndürülmüş ürünlerde her bir köşe noktası
/// diğer köşeleri bozmadan doğrudan ürünün gerçek köşelerine oturtulabilir.
/// </summary>
public class MeasurementBoxAdjustPage : ContentPage
{
    private readonly bool _isTopView;
    private readonly int _rectW;
    private readonly int _rectH;
    private readonly double _ppm;
    private readonly List<double[]> _altQuads;
    private int _altIndex;

    private readonly FreeQuadOverlayDrawable _drawable;
    private readonly GraphicsView _overlayView;
    private readonly Label _titleLbl;
    private readonly Label _hintLbl;
    private readonly Label _liveDimsLabel;
    private readonly Button? _nextCandidateBtn;
    private readonly Button? _modeToggleBtn;
    private readonly TaskCompletionSource<AdjustedBoxResult?> _tcs = new();

    private bool _isCaliperMode;
    private enum DragMode { None, Corner0, Corner1, Corner2, Corner3, MoveAll, CaliperTop, CaliperBottom, CaliperBand }
    private DragMode _dragMode = DragMode.None;
    private PointF _lastTouch;

    public MeasurementBoxAdjustPage(
        bool isTopView,
        byte[] rectifiedJpegBytes,
        int rectifiedWidthPx,
        int rectifiedHeightPx,
        double ppm,
        double[] initialQuadNorm,
        List<double[]>? altQuadsNorm = null)
    {
        _isTopView = isTopView;
        _isCaliperMode = !isTopView; // Yan profilde varsayılan olarak 2 yatay çizgili Kumpas Modu açılır!
        _rectW = Math.Max(1, rectifiedWidthPx);
        _rectH = Math.Max(1, rectifiedHeightPx);
        _ppm = Math.Max(0.01, ppm);
        _altQuads = altQuadsNorm != null && altQuadsNorm.Count > 0
            ? altQuadsNorm
            : new List<double[]> { NormalizeToQuad8(initialQuadNorm) };

        Title = isTopView ? "Üst Ölçüm Köşelerini Düzelt" : "Yan Profil Yükseklik Kumpası";
        BackgroundColor = Color.FromArgb("#0B1120");

        var startQuad = NormalizeToQuad8(initialQuadNorm);
        _drawable = new FreeQuadOverlayDrawable(_rectW, _rectH, _ppm, startQuad)
        {
            IsCaliperMode = _isCaliperMode
        };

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
        _overlayView.EndInteraction += (_, _) =>
        {
            _dragMode = DragMode.None;
            _drawable.ActiveCornerIndex = -1;
            _drawable.ActiveCaliperEdge = 0;
            _overlayView.Invalidate();
        };

        _titleLbl = new Label
        {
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

        _hintLbl = new Label
        {
            FontSize = 11,
            TextColor = Color.FromArgb("#94A3B8"),
            HorizontalTextAlignment = TextAlignment.Center,
            LineBreakMode = LineBreakMode.WordWrap
        };
        UpdateModeHeaderText();
        UpdateLiveLabel();

        var headerStack = new VerticalStackLayout
        {
            Spacing = 4,
            Children = { _titleLbl, _liveDimsLabel, _hintLbl }
        };

        if (!isTopView)
        {
            _modeToggleBtn = UiComponents.StyledButton(
                "4 Köşe Moduna Geç",
                Color.FromArgb("#0284C7"),
                height: 36,
                fontSize: 12);
            _modeToggleBtn.Clicked += (_, _) =>
            {
                _isCaliperMode = !_isCaliperMode;
                _drawable.IsCaliperMode = _isCaliperMode;
                _modeToggleBtn.Text = _isCaliperMode ? "4 Köşe Moduna Geç" : "Kumpas Moduna Geç (2 Çizgi)";
                UpdateModeHeaderText();
                UpdateLiveLabel();
                _overlayView.Invalidate();
            };
        }

        if (_altQuads.Count > 1)
        {
            _nextCandidateBtn = UiComponents.StyledButton(
                $"Sonraki Aday (1/{_altQuads.Count})",
                UiComponents.AccentBlue,
                height: 36,
                fontSize: 12);
            _nextCandidateBtn.Clicked += (_, _) =>
            {
                _altIndex = (_altIndex + 1) % _altQuads.Count;
                _drawable.SetQuad(NormalizeToQuad8(_altQuads[_altIndex]));
                _nextCandidateBtn.Text = $"Sonraki Aday ({_altIndex + 1}/{_altQuads.Count})";
                UpdateLiveLabel();
                _overlayView.Invalidate();
            };
        }

        if (_modeToggleBtn != null && _nextCandidateBtn != null)
        {
            var toolRow = UiComponents.TwoColGrid(_modeToggleBtn, _nextCandidateBtn, spacing: 8);
            toolRow.Margin = new Thickness(0, 4, 0, 0);
            headerStack.Children.Add(toolRow);
        }
        else if (_modeToggleBtn != null)
        {
            _modeToggleBtn.Margin = new Thickness(0, 4, 0, 0);
            headerStack.Children.Add(_modeToggleBtn);
        }
        else if (_nextCandidateBtn != null)
        {
            _nextCandidateBtn.Margin = new Thickness(0, 4, 0, 0);
            headerStack.Children.Add(_nextCandidateBtn);
        }

        var header = new Border
        {
            BackgroundColor = Color.FromArgb("#1E293B"),
            StrokeThickness = 0,
            Padding = new Thickness(14, 10),
            Content = headerStack
        };

        var canvasGrid = new Grid
        {
            Margin = new Thickness(6),
            Children = { bgImage, _overlayView }
        };

        var cancelBtn = UiComponents.StyledButton("İptal", Color.FromArgb("#334155"), height: 46, fontSize: 14);
        cancelBtn.Clicked += async (_, _) =>
        {
            _tcs.TrySetResult(null);
            await Navigation.PopModalAsync();
        };

        var applyBtn = UiComponents.StyledButton("Bu Ölçümü Onayla", UiComponents.Emerald, height: 46, fontSize: 14);
        applyBtn.Clicked += async (_, _) =>
        {
            var (p, s) = ComputeCurrentCm();
            _tcs.TrySetResult(new AdjustedBoxResult(_drawable.ExportQuad8(), p, s));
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

    public static double[] NormalizeToQuad8(double[]? input)
    {
        if (input is { Length: >= 8 })
        {
            var q = new double[8];
            for (int i = 0; i < 8; i++)
                q[i] = Math.Clamp(input[i], 0.01, 0.99);
            return q;
        }
        if (input is { Length: >= 4 })
        {
            double x0 = Math.Clamp(input[0], 0.01, 0.92);
            double y0 = Math.Clamp(input[1], 0.01, 0.92);
            double x1 = Math.Clamp(input[2], x0 + 0.04, 0.99);
            double y1 = Math.Clamp(input[3], y0 + 0.04, 0.99);
            return new[] { x0, y0, x1, y0, x1, y1, x0, y1 };
        }
        return new[] { 0.25, 0.20, 0.75, 0.20, 0.75, 0.80, 0.25, 0.80 };
    }

    private (decimal PrimaryCm, decimal SecondaryCm) ComputeCurrentCm()
    {
        var c = _drawable.Corners;
        double PxDist(int i, int j)
        {
            double dx = (c[j].X - c[i].X) * _rectW;
            double dy = (c[j].Y - c[i].Y) * _rectH;
            return Math.Max(1.0, Math.Sqrt(dx * dx + dy * dy));
        }

        // Karşılıklı kenar çiftlerinin ortalama piksel uzunluğu (eğik/serbest dörtgende tam mesafe)
        double topPx = PxDist(0, 1);
        double botPx = PxDist(3, 2);
        double leftPx = PxDist(0, 3);
        double rightPx = PxDist(1, 2);

        double pairACm = (((topPx + botPx) * 0.5) / _ppm) / 10.0;
        double pairBCm = (((leftPx + rightPx) * 0.5) / _ppm) / 10.0;

        if (_isTopView)
        {
            decimal shortCm = Math.Round((decimal)Math.Min(pairACm, pairBCm), 2);
            decimal longCm = Math.Round((decimal)Math.Max(pairACm, pairBCm), 2);
            return (shortCm, longCm);
        }
        else if (_isCaliperMode)
        {
            // Kumpas Modu: üst ve alt yatay çizgi arasındaki doğrudan dikey piksel mesafesi
            double yTop = (c[0].Y + c[1].Y) * 0.5;
            double yBot = (c[2].Y + c[3].Y) * 0.5;
            double hPx = Math.Max(1.0, Math.Abs(yBot - yTop) * _rectH);
            double heightCm = (hPx / _ppm) / 10.0;
            double horizCm = Math.Max(pairACm, pairBCm);
            return (Math.Round((decimal)heightCm, 2), Math.Round((decimal)horizCm, 2));
        }
        else
        {
            // Yan profilde dikey eksene daha yakın olan kenar çifti yüksekliktir
            double vertA = (Math.Abs((c[1].Y - c[0].Y) * _rectH) / topPx +
                            Math.Abs((c[2].Y - c[3].Y) * _rectH) / botPx) * 0.5;
            double vertB = (Math.Abs((c[3].Y - c[0].Y) * _rectH) / leftPx +
                            Math.Abs((c[2].Y - c[1].Y) * _rectH) / rightPx) * 0.5;

            double heightCm = vertA >= vertB ? pairACm : pairBCm;
            double horizCm = vertA >= vertB ? pairBCm : pairACm;
            return (Math.Round((decimal)heightCm, 2), Math.Round((decimal)horizCm, 2));
        }
    }

    private void UpdateModeHeaderText()
    {
        if (_isTopView)
        {
            _titleLbl.Text = "Üst Görsel — 4 Köşeyi Bağımsız Sürükleyin";
            _hintLbl.Text = "Her yeşil köşe noktası bağımsız taşınır; ortaya basıp tüm çerçeveyi kaydırabilirsiniz.";
        }
        else if (_isCaliperMode)
        {
            _titleLbl.Text = "Yan Profil — Yükseklik Kumpası (2 Yatay Çizgi)";
            _hintLbl.Text = "Üst çizgiyi kutunun tepesine, alt çizgiyi tabanına sürükleyin; Yükseklik (H) anında hesaplanır.";
        }
        else
        {
            _titleLbl.Text = "Yan Profil — 4 Köşeyi Bağımsız Sürükleyin";
            _hintLbl.Text = "Eğik kutular için her yeşil köşeyi ayrı sürükleyebilir veya Kumpas Moduna dönebilirsiniz.";
        }
    }

    private void UpdateLiveLabel()
    {
        var (p, s) = ComputeCurrentCm();
        _liveDimsLabel.Text = _isTopView
            ? $"Genişlik: {p:0.0} cm  •  Uzunluk: {s:0.0} cm"
            : _isCaliperMode
                ? $"Yükseklik (H): {p:0.00} cm"
                : $"Yükseklik: {p:0.0} cm  •  Yatay: {s:0.0} cm";
    }

    private void OnStartInteraction(object? sender, TouchEventArgs e)
    {
        if (e.Touches.Length == 0) return;
        var pt = e.Touches[0];
        _lastTouch = pt;

        var imgRect = _drawable.LastImageRect;
        if (imgRect.Width <= 1 || imgRect.Height <= 1) return;

        if (_isCaliperMode)
        {
            float yTopNorm = (_drawable.Corners[0].Y + _drawable.Corners[1].Y) * 0.5f;
            float yBotNorm = (_drawable.Corners[2].Y + _drawable.Corners[3].Y) * 0.5f;
            if (yTopNorm > yBotNorm) (yTopNorm, yBotNorm) = (yBotNorm, yTopNorm);

            float yTopPx = imgRect.Y + yTopNorm * imgRect.Height;
            float yBotPx = imgRect.Y + yBotNorm * imgRect.Height;
            float dTop = MathF.Abs(pt.Y - yTopPx);
            float dBot = MathF.Abs(pt.Y - yBotPx);
            const float lineHit = 48f;

            if (dTop <= lineHit && dTop <= dBot)
            {
                _dragMode = DragMode.CaliperTop;
                _drawable.ActiveCaliperEdge = 1;
            }
            else if (dBot <= lineHit)
            {
                _dragMode = DragMode.CaliperBottom;
                _drawable.ActiveCaliperEdge = 2;
            }
            else if (pt.Y > yTopPx && pt.Y < yBotPx)
            {
                _dragMode = DragMode.CaliperBand;
                _drawable.ActiveCaliperEdge = 3;
            }
            else
            {
                // Çizginin biraz dışına dokunulduysa en yakın çizgiyi seç
                _dragMode = dTop <= dBot ? DragMode.CaliperTop : DragMode.CaliperBottom;
                _drawable.ActiveCaliperEdge = dTop <= dBot ? 1 : 2;
            }
            _overlayView.Invalidate();
            return;
        }

        var screenPts = _drawable.GetScreenCorners(imgRect);
        const float hitR = 52f;

        // En yakın köşeyi seç (4 köşe birbirinden tamamen bağımsız!)
        int bestIdx = -1;
        float bestDist = hitR;
        for (int i = 0; i < 4; i++)
        {
            float d = Dist(pt, screenPts[i]);
            if (d <= bestDist)
            {
                bestDist = d;
                bestIdx = i;
            }
        }

        if (bestIdx >= 0)
        {
            _dragMode = bestIdx switch
            {
                0 => DragMode.Corner0,
                1 => DragMode.Corner1,
                2 => DragMode.Corner2,
                _ => DragMode.Corner3
            };
            _drawable.ActiveCornerIndex = bestIdx;
            _overlayView.Invalidate();
        }
        else if (IsPointInPolygon(pt, screenPts))
        {
            _dragMode = DragMode.MoveAll;
            _drawable.ActiveCornerIndex = -1;
        }
        else
        {
            _dragMode = DragMode.None;
            _drawable.ActiveCornerIndex = -1;
        }
    }

    private void OnDragInteraction(object? sender, TouchEventArgs e)
    {
        if (_dragMode == DragMode.None || e.Touches.Length == 0) return;
        var pt = e.Touches[0];
        var imgRect = _drawable.LastImageRect;
        if (imgRect.Width <= 1 || imgRect.Height <= 1) return;

        float dx = (pt.X - _lastTouch.X) / imgRect.Width;
        float dy = (pt.Y - _lastTouch.Y) / imgRect.Height;
        _lastTouch = pt;

        if (_dragMode == DragMode.CaliperTop)
        {
            float yBot = (_drawable.Corners[2].Y + _drawable.Corners[3].Y) * 0.5f;
            float yTop = Math.Clamp((_drawable.Corners[0].Y + _drawable.Corners[1].Y) * 0.5f + dy, 0.01f, yBot - 0.02f);
            _drawable.Corners[0] = new PointF(_drawable.Corners[0].X, yTop);
            _drawable.Corners[1] = new PointF(_drawable.Corners[1].X, yTop);
        }
        else if (_dragMode == DragMode.CaliperBottom)
        {
            float yTop = (_drawable.Corners[0].Y + _drawable.Corners[1].Y) * 0.5f;
            float yBot = Math.Clamp((_drawable.Corners[2].Y + _drawable.Corners[3].Y) * 0.5f + dy, yTop + 0.02f, 0.99f);
            _drawable.Corners[2] = new PointF(_drawable.Corners[2].X, yBot);
            _drawable.Corners[3] = new PointF(_drawable.Corners[3].X, yBot);
        }
        else if (_dragMode == DragMode.CaliperBand)
        {
            float yTop = (_drawable.Corners[0].Y + _drawable.Corners[1].Y) * 0.5f;
            float yBot = (_drawable.Corners[2].Y + _drawable.Corners[3].Y) * 0.5f;
            float clampedDy = Math.Clamp(dy, 0.01f - yTop, 0.99f - yBot);
            _drawable.Corners[0] = new PointF(_drawable.Corners[0].X, yTop + clampedDy);
            _drawable.Corners[1] = new PointF(_drawable.Corners[1].X, yTop + clampedDy);
            _drawable.Corners[2] = new PointF(_drawable.Corners[2].X, yBot + clampedDy);
            _drawable.Corners[3] = new PointF(_drawable.Corners[3].X, yBot + clampedDy);
        }
        else if (_dragMode == DragMode.MoveAll)
        {
            float minX = 1f, minY = 1f, maxX = 0f, maxY = 0f;
            for (int i = 0; i < 4; i++)
            {
                minX = Math.Min(minX, _drawable.Corners[i].X);
                minY = Math.Min(minY, _drawable.Corners[i].Y);
                maxX = Math.Max(maxX, _drawable.Corners[i].X);
                maxY = Math.Max(maxY, _drawable.Corners[i].Y);
            }
            float clampedDx = Math.Clamp(dx, 0.01f - minX, 0.99f - maxX);
            float clampedDy = Math.Clamp(dy, 0.01f - minY, 0.99f - maxY);
            for (int i = 0; i < 4; i++)
            {
                _drawable.Corners[i] = new PointF(
                    _drawable.Corners[i].X + clampedDx,
                    _drawable.Corners[i].Y + clampedDy);
            }
        }
        else
        {
            int idx = _dragMode switch
            {
                DragMode.Corner0 => 0,
                DragMode.Corner1 => 1,
                DragMode.Corner2 => 2,
                DragMode.Corner3 => 3,
                _ => -1
            };
            if (idx >= 0)
            {
                float nx = Math.Clamp(_drawable.Corners[idx].X + dx, 0.01f, 0.99f);
                float ny = Math.Clamp(_drawable.Corners[idx].Y + dy, 0.01f, 0.99f);

                // Köşenin başka bir köşeyle üst üste çökmesini önle
                bool tooClose = false;
                for (int j = 0; j < 4; j++)
                {
                    if (j == idx) continue;
                    float ddx = nx - _drawable.Corners[j].X;
                    float ddy = ny - _drawable.Corners[j].Y;
                    if (MathF.Sqrt(ddx * ddx + ddy * ddy) < 0.025f)
                    {
                        tooClose = true;
                        break;
                    }
                }
                if (!tooClose)
                {
                    _drawable.Corners[idx] = new PointF(nx, ny);
                }
            }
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

    private static bool IsPointInPolygon(PointF pt, PointF[] poly)
    {
        bool inside = false;
        for (int i = 0, j = poly.Length - 1; i < poly.Length; j = i++)
        {
            if (((poly[i].Y > pt.Y) != (poly[j].Y > pt.Y)) &&
                (pt.X < (poly[j].X - poly[i].X) * (pt.Y - poly[i].Y) / ((poly[j].Y - poly[i].Y) + 1e-6f) + poly[i].X))
            {
                inside = !inside;
            }
        }
        return inside;
    }

    private sealed class FreeQuadOverlayDrawable : IDrawable
    {
        private readonly int _rectW;
        private readonly int _rectH;
        private readonly double _ppm;
        private readonly float _imgAspect;

        public PointF[] Corners { get; } = new PointF[4];
        public int ActiveCornerIndex { get; set; } = -1;
        public bool IsCaliperMode { get; set; }
        public int ActiveCaliperEdge { get; set; } // 0=none, 1=top, 2=bottom, 3=band
        public RectF LastImageRect { get; private set; }

        public FreeQuadOverlayDrawable(int rectW, int rectH, double ppm, double[] quad8)
        {
            _rectW = Math.Max(1, rectW);
            _rectH = Math.Max(1, rectH);
            _ppm = Math.Max(0.01, ppm);
            _imgAspect = _rectW / (float)_rectH;
            SetQuad(quad8);
        }

        public void SetQuad(double[] quad8)
        {
            for (int i = 0; i < 4; i++)
            {
                Corners[i] = new PointF(
                    (float)Math.Clamp(quad8[i * 2], 0.01, 0.99),
                    (float)Math.Clamp(quad8[i * 2 + 1], 0.01, 0.99));
            }
        }

        public double[] ExportQuad8() => new double[]
        {
            Math.Round(Corners[0].X, 4), Math.Round(Corners[0].Y, 4),
            Math.Round(Corners[1].X, 4), Math.Round(Corners[1].Y, 4),
            Math.Round(Corners[2].X, 4), Math.Round(Corners[2].Y, 4),
            Math.Round(Corners[3].X, 4), Math.Round(Corners[3].Y, 4)
        };

        public PointF[] GetScreenCorners(RectF imgRect)
        {
            var pts = new PointF[4];
            for (int i = 0; i < 4; i++)
            {
                pts[i] = new PointF(
                    imgRect.X + Corners[i].X * imgRect.Width,
                    imgRect.Y + Corners[i].Y * imgRect.Height);
            }
            return pts;
        }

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

            if (IsCaliperMode)
            {
                DrawCaliperOverlay(canvas, LastImageRect);
                canvas.RestoreState();
                return;
            }

            var pts = GetScreenCorners(LastImageRect);

            // Seçim dışını serbest dörtgen etrafında yarı saydam karart (EvenOdd)
            var dimPath = new PathF();
            dimPath.MoveTo(drawX, drawY);
            dimPath.LineTo(drawX + drawW, drawY);
            dimPath.LineTo(drawX + drawW, drawY + drawH);
            dimPath.LineTo(drawX, drawY + drawH);
            dimPath.Close();

            dimPath.MoveTo(pts[0].X, pts[0].Y);
            dimPath.LineTo(pts[1].X, pts[1].Y);
            dimPath.LineTo(pts[2].X, pts[2].Y);
            dimPath.LineTo(pts[3].X, pts[3].Y);
            dimPath.Close();

            canvas.FillColor = Color.FromArgb("#80000000");
            canvas.FillPath(dimPath, WindingMode.EvenOdd);

            // Yeşil serbest dörtgen çerçevesi
            var quadPath = new PathF();
            quadPath.MoveTo(pts[0].X, pts[0].Y);
            quadPath.LineTo(pts[1].X, pts[1].Y);
            quadPath.LineTo(pts[2].X, pts[2].Y);
            quadPath.LineTo(pts[3].X, pts[3].Y);
            quadPath.Close();

            canvas.StrokeColor = Color.FromArgb("#22C55E");
            canvas.StrokeSize = 3f;
            canvas.DrawPath(quadPath);

            // İnce iç eksen kılavuzları (karşı kenar orta noktaları arası)
            PointF midTop = Mid(pts[0], pts[1]);
            PointF midBot = Mid(pts[3], pts[2]);
            PointF midLeft = Mid(pts[0], pts[3]);
            PointF midRight = Mid(pts[1], pts[2]);

            canvas.StrokeColor = Color.FromArgb("#6622C55E");
            canvas.StrokeSize = 1f;
            canvas.DrawLine(midTop, midBot);
            canvas.DrawLine(midLeft, midRight);

            // Kenar üzerinde anlık cm etiketleri (üst kenar + sağ kenar)
            DrawEdgeCmBadge(canvas, midTop, EdgeCm(0, 1));
            DrawEdgeCmBadge(canvas, midRight, EdgeCm(1, 2));

            // 4 bağımsız büyük dokunmatik köşe tutamacı
            for (int i = 0; i < 4; i++)
            {
                bool isActive = i == ActiveCornerIndex;
                float r = isActive ? 16f : 12f;

                if (isActive)
                {
                    canvas.FillColor = Color.FromArgb("#4438BDF8");
                    canvas.FillCircle(pts[i], 24f);
                }

                canvas.FillColor = Colors.White;
                canvas.FillCircle(pts[i], r);
                canvas.StrokeColor = isActive ? Color.FromArgb("#38BDF8") : Color.FromArgb("#16A34A");
                canvas.StrokeSize = isActive ? 4f : 3f;
                canvas.DrawCircle(pts[i], r);

                // Hassas nişangah noktası (köşenin tam merkezini gösterir)
                canvas.FillColor = isActive ? Color.FromArgb("#0284C7") : Color.FromArgb("#16A34A");
                canvas.FillCircle(pts[i], 2.5f);
            }

            canvas.RestoreState();
        }

        private void DrawCaliperOverlay(ICanvas canvas, RectF imgRect)
        {
            float yTopNorm = (Corners[0].Y + Corners[1].Y) * 0.5f;
            float yBotNorm = (Corners[2].Y + Corners[3].Y) * 0.5f;
            if (yTopNorm > yBotNorm) (yTopNorm, yBotNorm) = (yBotNorm, yTopNorm);

            float yTop = imgRect.Y + yTopNorm * imgRect.Height;
            float yBot = imgRect.Y + yBotNorm * imgRect.Height;
            float x0 = imgRect.X;
            float x1 = imgRect.X + imgRect.Width;

            // Üst ve alt bant dışını karart
            canvas.FillColor = Color.FromArgb("#88000000");
            canvas.FillRectangle(x0, imgRect.Y, imgRect.Width, Math.Max(0, yTop - imgRect.Y));
            canvas.FillRectangle(x0, yBot, imgRect.Width, Math.Max(0, (imgRect.Y + imgRect.Height) - yBot));

            // Kumpas aralığını hafif yeşil vurgula
            canvas.FillColor = Color.FromArgb("#2822C55E");
            canvas.FillRectangle(x0, yTop, imgRect.Width, Math.Max(1, yBot - yTop));

            // Üst ve Alt kumpas çizgileri
            var topColor = ActiveCaliperEdge == 1 ? Color.FromArgb("#38BDF8") : Color.FromArgb("#22C55E");
            var botColor = ActiveCaliperEdge == 2 ? Color.FromArgb("#38BDF8") : Color.FromArgb("#22C55E");

            canvas.StrokeColor = topColor;
            canvas.StrokeSize = ActiveCaliperEdge == 1 ? 4.5f : 3.2f;
            canvas.DrawLine(x0, yTop, x1, yTop);

            canvas.StrokeColor = botColor;
            canvas.StrokeSize = ActiveCaliperEdge == 2 ? 4.5f : 3.2f;
            canvas.DrawLine(x0, yBot, x1, yBot);

            // Sürükleme kulakçıkları (Üst solda, Alt sağda — çakışmayı önler!)
            DrawCaliperHandle(canvas, x0 + 54f, yTop, "▲ ÜST", topColor, ActiveCaliperEdge == 1);
            DrawCaliperHandle(canvas, x1 - 54f, yBot, "▼ ALT", botColor, ActiveCaliperEdge == 2);

            // Orta dikey çift yönlü ok + canlı H (cm) rozeti
            float cx = (x0 + x1) * 0.5f;
            float cy = (yTop + yBot) * 0.5f;
            canvas.StrokeColor = Colors.White;
            canvas.StrokeSize = 2f;
            canvas.DrawLine(cx, yTop + 3f, cx, yBot - 3f);
            // Ok başları
            canvas.DrawLine(cx - 6f, yTop + 10f, cx, yTop + 3f);
            canvas.DrawLine(cx + 6f, yTop + 10f, cx, yTop + 3f);
            canvas.DrawLine(cx - 6f, yBot - 10f, cx, yBot - 3f);
            canvas.DrawLine(cx + 6f, yBot - 10f, cx, yBot - 3f);

            double hCm = (Math.Max(1.0, (yBotNorm - yTopNorm) * _rectH) / _ppm) / 10.0;
            const float bw = 96f;
            const float bh = 26f;
            var badgeRect = new RectF(cx - bw * 0.5f, cy - bh * 0.5f, bw, bh);
            canvas.FillColor = Color.FromArgb("#E6065F46");
            canvas.FillRoundedRectangle(badgeRect, 13f);
            canvas.StrokeColor = Color.FromArgb("#34D399");
            canvas.StrokeSize = 1.8f;
            canvas.DrawRoundedRectangle(badgeRect, 13f);
            canvas.FontColor = Colors.White;
            canvas.FontSize = 13f;
            canvas.DrawString($"H = {hCm:0.00} cm", badgeRect, HorizontalAlignment.Center, VerticalAlignment.Center);
        }

        private static void DrawCaliperHandle(ICanvas canvas, float cx, float cy, string label, Color accent, bool active)
        {
            float bw = active ? 76f : 68f;
            float bh = active ? 28f : 24f;
            var rect = new RectF(cx - bw * 0.5f, cy - bh * 0.5f, bw, bh);
            canvas.FillColor = Color.FromArgb("#EE0F172A");
            canvas.FillRoundedRectangle(rect, bh * 0.5f);
            canvas.StrokeColor = accent;
            canvas.StrokeSize = active ? 3f : 2f;
            canvas.DrawRoundedRectangle(rect, bh * 0.5f);
            canvas.FontColor = Colors.White;
            canvas.FontSize = 11.5f;
            canvas.DrawString(label, rect, HorizontalAlignment.Center, VerticalAlignment.Center);
        }

        private double EdgeCm(int i, int j)
        {
            double dx = (Corners[j].X - Corners[i].X) * _rectW;
            double dy = (Corners[j].Y - Corners[i].Y) * _rectH;
            return (Math.Sqrt(dx * dx + dy * dy) / _ppm) / 10.0;
        }

        private static PointF Mid(PointF a, PointF b) => new((a.X + b.X) * 0.5f, (a.Y + b.Y) * 0.5f);

        private static void DrawEdgeCmBadge(ICanvas canvas, PointF center, double cm)
        {
            const float bw = 58f;
            const float bh = 20f;
            var rect = new RectF(center.X - bw * 0.5f, center.Y - bh * 0.5f, bw, bh);
            canvas.FillColor = Color.FromArgb("#CC0F172A");
            canvas.FillRoundedRectangle(rect, 6f);
            canvas.FontColor = Color.FromArgb("#34D399");
            canvas.FontSize = 11f;
            canvas.DrawString($"{cm:0.0} cm", rect, HorizontalAlignment.Center, VerticalAlignment.Center);
        }
    }
}
