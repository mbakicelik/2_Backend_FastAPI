using System;
using Microsoft.Maui.Graphics;

namespace SmartWarehouse.Client.Views;

public enum CameraCaptureStage
{
    TopDownView = 1,
    SideProfileView = 2
}

/// <summary>
/// P0-4 & P1-5: Canlı kamera önizlemesi üstüne bindirilen 5x5 cm ArUco kılavuz katmanı.
/// Üst çekimde koplanarite kuralını (marker ürünün üst yüzeyiyle aynı düzlemde) vurgular.
/// </summary>
public class ArUcoMarkerOverlayDrawable : IDrawable
{
    public CameraCaptureStage CurrentStage { get; set; } = CameraCaptureStage.TopDownView;
    public bool IsQualityReady { get; set; } = true;

    public void Draw(ICanvas canvas, RectF dirtyRect)
    {
        canvas.SaveState();

        float w = dirtyRect.Width;
        float h = dirtyRect.Height;
        float markerSide = Math.Min(w * 0.22f, h * 0.35f);
        float markerX = w * 0.06f;
        float groundY = h * 0.82f;
        float markerY = CurrentStage == CameraCaptureStage.TopDownView ? (h * 0.16f) : (groundY - markerSide);

        var guideColor = IsQualityReady ? Color.FromArgb("#10B981") : Color.FromArgb("#F59E0B");
        canvas.StrokeColor = guideColor;
        canvas.StrokeSize = 3f;
        canvas.StrokeDashPattern = new[] { 8f, 5f };
        canvas.DrawRoundedRectangle(new RectF(markerX, markerY, markerSide, markerSide), 6f);

        canvas.FontColor = Colors.White;
        canvas.FontSize = 13f;

        if (CurrentStage == CameraCaptureStage.TopDownView)
        {
            canvas.DrawString(
                "5x5 cm ARUCO\n(Ürünün ÜST Yüzeyiyle Aynı Düzlem)",
                markerX, markerY + markerSide + 6f, markerSide + 90f, 44f,
                HorizontalAlignment.Left, VerticalAlignment.Top);

            canvas.StrokeColor = Color.FromArgb("#60A5FA");
            var objRect = new RectF(w * 0.34f, h * 0.12f, w * 0.60f, h * 0.70f);
            canvas.DrawRoundedRectangle(objRect, 10f);
            canvas.DrawString(
                "ÜRÜN / KOLİ KUŞBAKIŞI ALANI\n(Kamerayı dik tutun, marker kenara değmesin)",
                objRect.X + 8f, objRect.Y + 8f, objRect.Width - 16f, 44f,
                HorizontalAlignment.Center, VerticalAlignment.Top);
        }
        else
        {
            canvas.DrawString(
                "5x5 cm ARUCO\n(Dik & Ön Yüz Hizasında)",
                markerX, Math.Max(8f, markerY - 42f), markerSide + 90f, 40f,
                HorizontalAlignment.Left, VerticalAlignment.Top);

            canvas.StrokeDashPattern = null;
            canvas.StrokeColor = Color.FromArgb("#F59E0B");
            canvas.StrokeSize = 2.5f;
            canvas.DrawLine(w * 0.04f, groundY, w * 0.96f, groundY);

            canvas.StrokeDashPattern = new[] { 8f, 5f };
            canvas.StrokeColor = Color.FromArgb("#60A5FA");
            var sideObjRect = new RectF(w * 0.34f, h * 0.16f, w * 0.60f, groundY - (h * 0.16f));
            canvas.DrawRoundedRectangle(sideObjRect, 8f);
            canvas.DrawString(
                "YAN PROFİL YÜKSEKLİK ALANI",
                sideObjRect.X + 8f, sideObjRect.Y + 8f, sideObjRect.Width - 16f, 34f,
                HorizontalAlignment.Center, VerticalAlignment.Top);
        }

        canvas.RestoreState();
    }
}
