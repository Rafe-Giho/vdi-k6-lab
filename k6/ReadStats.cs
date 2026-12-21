// Build in a private temporary directory with the Windows .NET Framework compiler.
using System;
using System.IO;
using System.Text;
using Windows.Media.Ocr;
using Windows.Graphics.Imaging;
using Windows.Storage;
class ReadStats {
    static T Finish<T>(Windows.Foundation.IAsyncOperation<T> operation) {
        var start = System.Diagnostics.Stopwatch.StartNew();
        while (operation.Status == Windows.Foundation.AsyncStatus.Started) {
            if (start.Elapsed.TotalSeconds > 30) throw new TimeoutException();
            System.Threading.Thread.Sleep(10);
        }
        return operation.GetResults();
    }
    static void Main(string[] args) {
        Console.OutputEncoding = new UTF8Encoding(false);
        var engine = OcrEngine.TryCreateFromUserProfileLanguages();
        if (engine == null) throw new InvalidOperationException("OCR unavailable");
        foreach (var name in Directory.GetFiles(args[0], "*.png")) {
            var file = Finish(StorageFile.GetFileFromPathAsync(name));
            using (var input = Finish(file.OpenReadAsync())) {
                var decoder = Finish(BitmapDecoder.CreateAsync(input));
                using (var bitmap = Finish(decoder.GetSoftwareBitmapAsync())) {
                    var result = Finish(engine.RecognizeAsync(bitmap));
                    Console.WriteLine(Path.GetFileName(name) + "\t" + result.Text.Replace('\r',' ').Replace('\n',' '));
                }
            }
        }
    }
}
