using System;
using System.Collections.Generic;
using Microsoft.Maui.Graphics;
using SmartWarehouse.Client.Models;

namespace SmartWarehouse.Client.Views;

/// <summary>
/// Statik kılavuz çizgileri olmadan, kamera önizlemesi üzerinde canlı tespit edilen
/// ArUco işaretini MAVİ, ürünü YEŞİL yarı saydam katman + net çerçeve + anlık cm
/// etiketiyle kaplayan çizim katmanı.
/// </summary>
public class LiveDetectionOverlayDrawable : IDrawable
{
    public bool IsSideView { get; set; }
    public LiveDetectResponseDto? LatestDetection { get; set; }
    public double? TapNormX { get; set; }
    public double? TapNormY { get; set; }
    public float AutoCaptureProgress { get; set; } // 0..1

    public void Draw(ICanvas canvas, RectF dirtyRect)
    {
        canvas.SaveState();

        float w = dirtyRect.Width;
        float h = dirtyRect.Height;
        var det = LatestDetection;

        // 1. ÜRÜN — YEŞİL KAPLAMA & ÇERÇEVE + CANLI CM ETİKETİ
        if (det is { ProductDetected: true })
        {
            var polyNorm = det.ProductPolygonNorm is { Count: >= 6 }
                ? det.ProductPolygonNorm
                : det.ProductQuadNorm;

            if (polyNorm is { Count: >= 6 })
            {
                var prodPath = BuildClosedPath(polyNorm, w, h);
                canvas.FillColor = Color.FromArgb("#4222C55E");
                canvas.FillPath(prodPath);
                canvas.StrokeColor = Color.FromArgb("#22C55E");
                canvas.StrokeSize = 3.5f;
                canvas.StrokeLineJoin = LineJoin.Round;
                canvas.DrawPath(prodPath);
            }

            // Dış 4 köşe çerçevesini ince parlak yeşil çizgiyle vurgula (poligon karmaşıksa net kutu görünümü verir)
            if (det.ProductQuadNorm is { Count: >= 8 })
            {
                var quadPath = BuildClosedPath(det.ProductQuadNorm, w, h);
                canvas.StrokeColor = Color.FromArgb("#CC4ADE80");
                canvas.StrokeSize = 2f;
                canvas.DrawPath(quadPath);

                // Seçenek 2: Yan çekimde üst ve alt yükseklik kenarlarını canlı kumpas çizgisi olarak vurgula
                if (IsSideView)
                {
                    float x0 = (float)det.ProductQuadNorm[0] * w;
                    float y0 = (float)det.ProductQuadNorm[1] * h;
                    float x1 = (float)det.ProductQuadNorm[2] * w;
                    float y1 = (float)det.ProductQuadNorm[3] * h;
                    float x2 = (float)det.ProductQuadNorm[4] * w;
                    float y2 = (float)det.ProductQuadNorm[5] * h;
                    float x3 = (float)det.ProductQuadNorm[6] * w;
                    float y3 = (float)det.ProductQuadNorm[7] * h;

                    // Parlak ÜST (P0->P1) ve ALT (P3->P2) yükseklik kenarları
                    canvas.StrokeColor = Color.FromArgb("#F0FDF4");
                    canvas.StrokeSize = 3.8f;
                    canvas.StrokeLineCap = LineCap.Round;
                    canvas.DrawLine(x0, y0, x1, y1);
                    canvas.DrawLine(x3, y3, x2, y2);

                    // Köşe çentik noktaları (kutu köşelerine kilitlendiğini net gösterir)
                    canvas.FillColor = Color.FromArgb("#4ADE80");
                    canvas.FillCircle(x0, y0, 4.5f);
                    canvas.FillCircle(x1, y1, 4.5f);
                    canvas.FillCircle(x2, y2, 4.5f);
                    canvas.FillCircle(x3, y3, 4.5f);
                }

                // Canlı ölçü etiketi (ürünün üst orta noktasında)
                if (det.EstimatedPrimaryCm.HasValue)
                {
                    var (minX, minY, maxX, _) = GetBounds(det.ProductQuadNorm, w, h);
                    float cx = (minX + maxX) * 0.5f;
                    float labelY = Math.Max(82f, minY - 30f);
                    string dimText = IsSideView
                        ? $"H: {det.EstimatedPrimaryCm.Value:0.0} cm" +
                          (det.EstimatedSecondaryCm.HasValue ? $" • Yatay {det.EstimatedSecondaryCm.Value:0.0} cm" : "")
                        : det.EstimatedSecondaryCm.HasValue
                            ? $"{det.EstimatedPrimaryCm.Value:0.0} × {det.EstimatedSecondaryCm.Value:0.0} cm"
                            : $"{det.EstimatedPrimaryCm.Value:0.0} cm";

                    DrawPillBadge(canvas, cx, labelY, dimText, Color.FromArgb("#DD065F46"), Color.FromArgb("#34D399"));
                }
            }
        }

        // 2. ARUCO MARKER — MAVİ KAPLAMA & ÇERÇEVE + ID ETİKETİ
        if (det is { MarkerDetected: true, MarkerQuadNorm.Count: >= 8 })
        {
            var markerPath = BuildClosedPath(det.MarkerQuadNorm, w, h);
            canvas.FillColor = Color.FromArgb("#4D0EA5E9");
            canvas.FillPath(markerPath);
            canvas.StrokeColor = Color.FromArgb("#38BDF8");
            canvas.StrokeSize = 3.2f;
            canvas.StrokeLineJoin = LineJoin.Round;
            canvas.DrawPath(markerPath);

            var (minX, minY, maxX, _) = GetBounds(det.MarkerQuadNorm, w, h);
            float cx = (minX + maxX) * 0.5f;
            float labelY = Math.Max(82f, minY - 26f);
            DrawPillBadge(
                canvas,
                cx,
                labelY,
                $"ArUco #{det.MarkerId ?? 0}",
                Color.FromArgb("#DD0C4A6E"),
                Color.FromArgb("#38BDF8"));
        }

        // 3. KULLANICI DOKUN-SEÇ HEDEFİ (Tap-to-Select)
        if (TapNormX.HasValue && TapNormY.HasValue)
        {
            float tx = (float)TapNormX.Value * w;
            float ty = (float)TapNormY.Value * h;

            canvas.FillColor = Color.FromArgb("#3334D399");
            canvas.FillCircle(tx, ty, 22f);
            canvas.StrokeColor = Colors.White;
            canvas.StrokeSize = 2.5f;
            canvas.DrawCircle(tx, ty, 15f);
            canvas.StrokeColor = Color.FromArgb("#22C55E");
            canvas.StrokeSize = 2f;
            canvas.DrawLine(tx - 9f, ty, tx + 9f, ty);
            canvas.DrawLine(tx, ty - 9f, tx, ty + 9f);
        }

        // 4. OTO ÇEKİM KARARLILIK İLERLEME ÇUBUĞU
        if (AutoCaptureProgress > 0.01f)
        {
            float barW = Math.Min(220f, w * 0.55f);
            float barX = (w - barW) * 0.5f;
            float barY = 104f;
            canvas.FillColor = Color.FromArgb("#AA0F172A");
            canvas.FillRoundedRectangle(barX, barY, barW, 8f, 4f);
            canvas.FillColor = Color.FromArgb("#22C55E");
            canvas.FillRoundedRectangle(barX, barY, barW * Math.Clamp(AutoCaptureProgress, 0f, 1f), 8f, 4f);
        }

        canvas.RestoreState();
    }

    private static PathF BuildClosedPath(IReadOnlyList<double> coords, float w, float h)
    {
        var path = new PathF();
        int count = coords.Count / 2;
        for (int i = 0; i < count; i++)
        {
            float px = (float)coords[i * 2] * w;
            float py = (float)coords[i * 2 + 1] * h;
            if (i == 0) path.MoveTo(px, py);
            else path.LineTo(px, py);
        }
        path.Close();
        return path;
    }

    private static (float MinX, float MinY, float MaxX, float MaxY) GetBounds(IReadOnlyList<double> coords, float w, float h)
    {
        float minX = w, minY = h, maxX = 0, maxY = 0;
        int count = coords.Count / 2;
        for (int i = 0; i < count; i++)
        {
            float px = (float)coords[i * 2] * w;
            float py = (float)coords[i * 2 + 1] * h;
            if (px < minX) minX = px;
            if (py < minY) minY = py;
            if (px > maxX) maxX = px;
            if (py > maxY) maxY = py;
        }
        return (minX, minY, maxX, maxY);
    }

    private static void DrawPillBadge(ICanvas canvas, float centerX, float centerY, string text, Color bg, Color border)
    {
        float estW = Math.Max(78f, text.Length * 7.6f + 18f);
        const float bh = 24f;
        float bx = Math.Clamp(centerX - estW * 0.5f, 8f, 10000f);
        var rect = new RectF(bx, centerY - bh * 0.5f, estW, bh);

        canvas.FillColor = bg;
        canvas.FillRoundedRectangle(rect, 12f);
        canvas.StrokeColor = border;
        canvas.StrokeSize = 1.5f;
        canvas.DrawRoundedRectangle(rect, 12f);

        canvas.FontColor = Colors.White;
        canvas.FontSize = 11.5f;
        canvas.DrawString(text, rect, HorizontalAlignment.Center, VerticalAlignment.Center);
    }
}
