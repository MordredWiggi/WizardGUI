import 'package:flutter/widgets.dart';

/// Places in the app that the tutorial can point at.
enum TourTarget { group, players, mode, start, entry, complete, actions }

/// Provided by the tutorial around its own copies of the screens. Screens that
/// are used normally don't have it, so anchors do nothing there.
class TourTargets extends InheritedWidget {
  final Map<TourTarget, GlobalKey> keys;

  const TourTargets({super.key, required this.keys, required super.child});

  /// Whether [context] belongs to a screen shown by the tutorial.
  static bool isActive(BuildContext context) =>
      context.getInheritedWidgetOfExactType<TourTargets>() != null;

  @override
  bool updateShouldNotify(TourTargets oldWidget) => keys != oldWidget.keys;
}

/// Marks [child] as the place that [target] stands for.
class TourAnchor extends StatelessWidget {
  final TourTarget target;
  final Widget child;

  const TourAnchor({super.key, required this.target, required this.child});

  @override
  Widget build(BuildContext context) {
    final key = context
        .dependOnInheritedWidgetOfExactType<TourTargets>()
        ?.keys[target];
    return key == null ? child : KeyedSubtree(key: key, child: child);
  }
}
