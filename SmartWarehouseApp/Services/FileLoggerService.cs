using System;
using System.IO;
using Microsoft.Maui.Storage;

namespace SmartWarehouse.Client.Services;

public interface IFileLoggerService
{
    string LogFilePath { get; }
    void Info(string message);
    void Error(string message, Exception? exception = null);
}

/// <summary>
/// P0-6: Release derlemelerinde de kalıcı hata kaydı tutan dosya günlükçüsü.
/// </summary>
public class FileLoggerService : IFileLoggerService
{
    private readonly object _sync = new();
    public string LogFilePath { get; }

    public FileLoggerService()
    {
        var dir = Path.Combine(FileSystem.AppDataDirectory, "logs");
        Directory.CreateDirectory(dir);
        LogFilePath = Path.Combine(dir, "smartwarehouse.log");
    }

    public void Info(string message) => Write("INFO", message, null);

    public void Error(string message, Exception? exception = null) => Write("ERROR", message, exception);

    private void Write(string level, string message, Exception? exception)
    {
        try
        {
            var line = $"[{DateTime.UtcNow:O}] [{level}] {message}";
            if (exception != null)
            {
                line += Environment.NewLine + exception;
            }
            lock (_sync)
            {
                File.AppendAllText(LogFilePath, line + Environment.NewLine);
            }
        }
        catch
        {
            // Günlük yazma hatası uygulamayı çökertmemelidir.
        }
    }
}
