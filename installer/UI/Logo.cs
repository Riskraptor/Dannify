using System.Windows;
using System.Windows.Media;

namespace Dannify.Setup.UI
{
    /// <summary>
    /// The Dannify mark: a D folded from a green ribbon, a play button in its
    /// hollow and sound on either side, on a dark glass tile with a glowing
    /// rim. Written by packaging/brand/make_icons.py, from the drawing every
    /// other icon comes from; change it there. Built as vectors so it is
    /// sharp at any display scale.
    /// </summary>
    internal static class Logo
    {
        private const string Stem = "F1 M330,302 Q330,270 362,270 L378,271 C452,286 494,350 494,432 L494,716 C494,816 424,896 356,948 Q330,962 330,930 Z";
        private const string Bowl = "F1 M362,270 H688 C846,270 962,420 962,610 C962,800 846,950 688,950 H352 C420,892 482,842 562,816 C642,792 702,774 736,744 C776,710 792,660 792,606 C792,546 770,496 730,470 C690,446 622,430 570,400 C500,360 442,290 362,270 Z";
        private const string Face = "F1 M680,444 C800,466 868,534 868,610 C868,694 806,748 724,764 L736,744 C776,710 792,660 792,606 C792,546 770,496 730,470 Z";
        private const string Play = "F1 M548,508 C548,492 562,484 575,493 L706,588 C720,598 720,618 706,628 L575,723 C562,732 548,724 548,708 Z";

        private static Color C(string hex) => (Color)ColorConverter.ConvertFromString(hex);

        public static DrawingImage Build()
        {
            var tileShape = new RectangleGeometry(new Rect(80, 74, 1096, 1096), 236, 236);
            var bg = new RadialGradientBrush { MappingMode = BrushMappingMode.Absolute,
                Center = new Point(627, 600), GradientOrigin = new Point(627, 600), RadiusX = 640, RadiusY = 640 };
            bg.GradientStops.Add(new GradientStop(C("#FF15402A"), 0.0));
            bg.GradientStops.Add(new GradientStop(C("#FF0A1D13"), 0.42));
            bg.GradientStops.Add(new GradientStop(C("#FF020604"), 1.0));
            var rim = new LinearGradientBrush { MappingMode = BrushMappingMode.Absolute, StartPoint = new Point(80, 74), EndPoint = new Point(1176, 1170) };
            rim.GradientStops.Add(new GradientStop(C("#FF7CF77E"), 0.0));
            rim.GradientStops.Add(new GradientStop(C("#FF2FE27A"), 0.45));
            rim.GradientStops.Add(new GradientStop(C("#FF29E07C"), 0.8));
            rim.GradientStops.Add(new GradientStop(C("#FF9BFF3C"), 1.0));
            var stem = new LinearGradientBrush { MappingMode = BrushMappingMode.Absolute, StartPoint = new Point(330, 270), EndPoint = new Point(470, 950) };
            stem.GradientStops.Add(new GradientStop(C("#FFB2F743"), 0.0));
            stem.GradientStops.Add(new GradientStop(C("#FF5BE36A"), 0.4));
            stem.GradientStops.Add(new GradientStop(C("#FF14B98C"), 1.0));
            var bowl = new LinearGradientBrush { MappingMode = BrushMappingMode.Absolute, StartPoint = new Point(420, 270), EndPoint = new Point(820, 950) };
            bowl.GradientStops.Add(new GradientStop(C("#FFD2FA78"), 0.0));
            bowl.GradientStops.Add(new GradientStop(C("#FF74F07A"), 0.28));
            bowl.GradientStops.Add(new GradientStop(C("#FF2EE97C"), 0.55));
            bowl.GradientStops.Add(new GradientStop(C("#FF17C98A"), 0.82));
            bowl.GradientStops.Add(new GradientStop(C("#FF0FA88A"), 1.0));
            var face = new LinearGradientBrush { MappingMode = BrushMappingMode.Absolute, StartPoint = new Point(785, 0), EndPoint = new Point(872, 0) };
            face.GradientStops.Add(new GradientStop(C("#F2075A3E"), 0.0));
            face.GradientStops.Add(new GradientStop(C("#8C0B7A52"), 0.55));
            face.GradientStops.Add(new GradientStop(C("#0014A065"), 1.0));
            var play = new LinearGradientBrush { MappingMode = BrushMappingMode.Absolute, StartPoint = new Point(560, 495), EndPoint = new Point(700, 725) };
            play.GradientStops.Add(new GradientStop(C("#FFB4FFCB"), 0.0));
            play.GradientStops.Add(new GradientStop(C("#FF26DDB6"), 1.0));
            var bar = new LinearGradientBrush { MappingMode = BrushMappingMode.Absolute, StartPoint = new Point(0, 428), EndPoint = new Point(0, 782) };
            bar.GradientStops.Add(new GradientStop(C("#FF3CF488"), 0.0));
            bar.GradientStops.Add(new GradientStop(C("#FF12CDA0"), 1.0));

            var all = new DrawingGroup();
            all.Children.Add(new GeometryDrawing(Brushes.Transparent, null, new RectangleGeometry(new Rect(0, 0, 1254, 1254))));

            // The rim's glow, outside the tile.
            all.Children.Add(new GeometryDrawing(null, new Pen(new SolidColorBrush(C("#0F1ED877")), 40), tileShape));
            all.Children.Add(new GeometryDrawing(null, new Pen(new SolidColorBrush(C("#1A1ED877")), 28), tileShape));
            all.Children.Add(new GeometryDrawing(null, new Pen(new SolidColorBrush(C("#291ED877")), 18), tileShape));

            // The glass, lit green toward its rim.
            var inside = new DrawingGroup { ClipGeometry = tileShape };
            inside.Children.Add(new GeometryDrawing(bg, null, tileShape));
            inside.Children.Add(new GeometryDrawing(null, new Pen(new SolidColorBrush(C("#0D1ED877")), 150), tileShape));
            inside.Children.Add(new GeometryDrawing(null, new Pen(new SolidColorBrush(C("#121ED877")), 100), tileShape));
            inside.Children.Add(new GeometryDrawing(null, new Pen(new SolidColorBrush(C("#1A1ED877")), 56), tileShape));
            all.Children.Add(inside);
            all.Children.Add(new GeometryDrawing(null, new Pen(rim, 13), tileShape));

            // The sound, the D and its play button.
            all.Children.Add(new GeometryDrawing(bar, null, Geometry.Parse("M146,559 A14,14 0 0 1 174,559 V656 A14,14 0 0 1 146,656 Z")));
            all.Children.Add(new GeometryDrawing(bar, null, Geometry.Parse("M193,502 A14,14 0 0 1 221,502 V708 A14,14 0 0 1 193,708 Z")));
            all.Children.Add(new GeometryDrawing(bar, null, Geometry.Parse("M240,442 A14,14 0 0 1 268,442 V768 A14,14 0 0 1 240,768 Z")));
            all.Children.Add(new GeometryDrawing(bar, null, Geometry.Parse("M986,442 A14,14 0 0 1 1014,442 V768 A14,14 0 0 1 986,768 Z")));
            all.Children.Add(new GeometryDrawing(bar, null, Geometry.Parse("M1033,502 A14,14 0 0 1 1061,502 V708 A14,14 0 0 1 1033,708 Z")));
            all.Children.Add(new GeometryDrawing(bar, null, Geometry.Parse("M1080,559 A14,14 0 0 1 1108,559 V656 A14,14 0 0 1 1080,656 Z")));
            all.Children.Add(new GeometryDrawing(bowl, null, Geometry.Parse(Bowl)));
            all.Children.Add(new GeometryDrawing(face, null, Geometry.Parse(Face)));
            all.Children.Add(new GeometryDrawing(stem, null, Geometry.Parse(Stem)));
            all.Children.Add(new GeometryDrawing(play, null, Geometry.Parse(Play)));

            all.Freeze();
            var image = new DrawingImage(all);
            image.Freeze();
            return image;
        }
    }
}
