using System;
using System.IO;
using System.Reflection;
using System.Threading.Tasks;
using CommunityToolkit.Maui.Views;
using Microsoft.Maui.ApplicationModel;

namespace SmartWarehouse.Client.Services;

public sealed record PreviewFrameSnapshot(byte[] JpegBytes, double AspectRatio);

/// <summary>
/// Android CameraX PreviewView üzerinden deklanşör sesi çıkarmadan, önizlemeyi dondurmadan
/// ve ekranla birebir aynı kırpma/döndürme oranında (~5 ms) canlı önizleme karesi yakalar;
/// ayrıca CommunityToolkit 5.0.0'da eksik olan gerçek Android CameraX EnableTorch kontrolünü sağlar.
/// </summary>
public static class CameraPreviewFrameGrabber
{
    public static async Task<bool> TrySetTorchAsync(CameraView cameraView, bool enable)
    {
#if ANDROID
        try
        {
            return await MainThread.InvokeOnMainThreadAsync(() =>
            {
                var handler = cameraView.Handler;
                if (handler == null) return false;

                var camControl = FindCameraControl(handler);
                if (camControl != null)
                {
                    camControl.EnableTorch(enable);
                    return true;
                }
                return false;
            });
        }
        catch
        {
            return false;
        }
#else
        await Task.CompletedTask;
        return false;
#endif
    }

#if ANDROID
    private static AndroidX.Camera.Core.ICameraControl? FindCameraControl(object root)
    {
        const BindingFlags flags = BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic;

        static AndroidX.Camera.Core.ICameraControl? ExtractDirect(object obj)
        {
            if (obj is AndroidX.Camera.Core.ICameraControl cc)
                return cc;
            if (obj is AndroidX.Camera.Core.ICamera cam)
                return cam.CameraControl;
            return null;
        }

        var direct = ExtractDirect(root);
        if (direct != null) return direct;

        // Handler -> CameraManager -> ICamera / ICameraControl (2 seviye tarama)
        foreach (var field in root.GetType().GetFields(flags))
        {
            object? val;
            try { val = field.GetValue(root); } catch { continue; }
            if (val == null) continue;

            var hit = ExtractDirect(val);
            if (hit != null) return hit;

            if (val.GetType().Name.Contains("CameraManager", StringComparison.OrdinalIgnoreCase))
            {
                foreach (var innerField in val.GetType().GetFields(flags))
                {
                    object? innerVal;
                    try { innerVal = innerField.GetValue(val); } catch { continue; }
                    if (innerVal == null) continue;
                    var innerHit = ExtractDirect(innerVal);
                    if (innerHit != null) return innerHit;
                }
            }
        }

        foreach (var prop in root.GetType().GetProperties(flags))
        {
            if (prop.GetIndexParameters().Length > 0) continue;
            object? val;
            try { val = prop.GetValue(root); } catch { continue; }
            if (val == null) continue;

            var hit = ExtractDirect(val);
            if (hit != null) return hit;

            if (val.GetType().Name.Contains("CameraManager", StringComparison.OrdinalIgnoreCase))
            {
                foreach (var innerField in val.GetType().GetFields(flags))
                {
                    object? innerVal;
                    try { innerVal = innerField.GetValue(val); } catch { continue; }
                    if (innerVal == null) continue;
                    var innerHit = ExtractDirect(innerVal);
                    if (innerHit != null) return innerHit;
                }
            }
        }

        return null;
    }
#endif

    public static async Task<PreviewFrameSnapshot?> GrabPreviewJpegAsync(
        CameraView cameraView,
        int maxEdgePx = 560,
        int jpegQuality = 70)
    {
#if ANDROID
        try
        {
            return await MainThread.InvokeOnMainThreadAsync(() =>
            {
                if (cameraView.Handler?.PlatformView is not Android.Views.View rootView)
                    return null;

                Android.Graphics.Bitmap? rawBmp = null;
                var previewView = FindViewOfType<AndroidX.Camera.View.PreviewView>(rootView);
                if (previewView != null)
                {
                    rawBmp = previewView.Bitmap;
                }
                else
                {
                    var textureView = FindViewOfType<Android.Views.TextureView>(rootView);
                    rawBmp = textureView?.Bitmap;
                }

                if (rawBmp == null || rawBmp.Width <= 0 || rawBmp.Height <= 0)
                {
                    rawBmp?.Dispose();
                    return null;
                }

                Android.Graphics.Bitmap? scaledBmp = null;
                try
                {
                    double aspect = rawBmp.Width / (double)rawBmp.Height;
                    int longEdge = Math.Max(rawBmp.Width, rawBmp.Height);
                    Android.Graphics.Bitmap toEncode = rawBmp;

                    if (longEdge > maxEdgePx)
                    {
                        double scale = maxEdgePx / (double)longEdge;
                        int nw = Math.Max(1, (int)Math.Round(rawBmp.Width * scale));
                        int nh = Math.Max(1, (int)Math.Round(rawBmp.Height * scale));
                        scaledBmp = Android.Graphics.Bitmap.CreateScaledBitmap(rawBmp, nw, nh, true);
                        if (scaledBmp != null)
                            toEncode = scaledBmp;
                    }

                    using var ms = new MemoryStream();
                    toEncode.Compress(Android.Graphics.Bitmap.CompressFormat.Jpeg!, jpegQuality, ms);
                    var bytes = ms.ToArray();
                    return bytes.Length > 0 ? new PreviewFrameSnapshot(bytes, aspect) : null;
                }
                finally
                {
                    if (scaledBmp != null && !ReferenceEquals(scaledBmp, rawBmp))
                    {
                        scaledBmp.Recycle();
                        scaledBmp.Dispose();
                    }
                    rawBmp.Recycle();
                    rawBmp.Dispose();
                }
            });
        }
        catch
        {
            return null;
        }
#else
        await Task.CompletedTask;
        return null;
#endif
    }

#if ANDROID
    private static T? FindViewOfType<T>(Android.Views.View view) where T : Android.Views.View
    {
        if (view is T direct)
            return direct;

        if (view is Android.Views.ViewGroup group)
        {
            for (int i = 0; i < group.ChildCount; i++)
            {
                var child = group.GetChildAt(i);
                if (child == null) continue;
                var found = FindViewOfType<T>(child);
                if (found != null)
                    return found;
            }
        }
        return null;
    }
#endif
}
