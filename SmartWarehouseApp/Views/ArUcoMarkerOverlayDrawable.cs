using System;
using Microsoft.Maui.Graphics;

namespace SmartWarehouse.Client.Views;

public enum CameraCaptureStage
{
    TopDownView = 1,
    SideProfileView = 2
}

/// <summary>
/// P0-4 ve P1-5: Canlı kamera önizlemesi üstüne bindirilen 5x5 cm ArUco kılavuz katmanı.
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
        float markerSide = Math.Min(w * 0.22f, h * 0.24f);
        float markerX = w * 0.06f;
        float groundY = h * 0.78f;
        float markerY = CurrentStage == CameraCaptureStage.TopDownView ? (h * 0.20f) : (groundY - markerSide);

        var guideColor = IsQualityReady ? Color.FromArgb("#10B981") : Color.FromArgb("#F59E0B");
        canvas.StrokeColor = guideColor;
        canvas.StrokeSize = 3f;
        canvas.StrokeDashPattern = new[] { 8f, 5f };
        canvas.DrawRoundedRectangle(new RectF(markerX, markerY, markerSide, markerSide), 8f);

        canvas.FontColor = Colors.White;
        canvas.FontSize = 12f;

        if (CurrentStage == CameraCaptureStage.TopDownView)
        {
            canvas.DrawString(
                "5×5 cm ARUCO\n(Kesilmiş 7×7 kart,\nüst yüzey hizası)",
                markerX, markerY + markerSide + 8f, markerSide + 70f, 56f,
                HorizontalAlignment.Left, VerticalAlignment.Top);

            canvas.StrokeColor = Color.FromArgb("#38BDF8");
            var objRect = new RectF(w * 0.34f, h * 0.18f, w * 0.60f, h * 0.58f);
            canvas.DrawRoundedRectangle(objRect, 12f);
            canvas.DrawString(
                "ÜRÜN / KOLİ ALANI\n(Kadraj kenarına değmesin)",
                objRect.X + 8f, objRect.Y + 10f, objRect.Width - 16f, 44f,
                HorizontalAlignment.Center, VerticalAlignment.Top);
        }
        else
        {
            canvas.DrawString(
                "5×5 cm ARUCO\n(Dik & ön yüz hizası)",
                markerX, Math.Max(68f, markerY - 46f), markerSide + 80f, 42f,
                HorizontalAlignment.Left, VerticalAlignment.Top);

            canvas.StrokeDashPattern = null;
            canvas.StrokeColor = Color.FromArgb("#F59E0B");
            canvas.StrokeSize = 2.5f;
            canvas.DrawLine(w * 0.04f, groundY, w * 0.96f, groundY);

            canvas.StrokeDashPattern = new[] { 8f, 5f };
            canvas.StrokeColor = Color.FromArgb("#38BDF8");
            var sideObjRect = new RectF(w * 0.34f, h * 0.20f, w * 0.60f, groundY - (h * 0.20f));
            canvas.DrawRoundedRectangle(sideObjRect, 10f);
            canvas.DrawString(
                "YAN PROFİL ALANI\n(Masa çizgisi sarı hatta)",
                sideObjRect.X + 8f, sideObjRect.Y + 10f, sideObjRect.Width - 16f, 44f,
                HorizontalAlignment.Center, VerticalAlignment.Top);
        }

        canvas.RestoreState();
    }
}
