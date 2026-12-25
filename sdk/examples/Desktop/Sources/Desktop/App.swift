import AppKit
import BloodNativeKit
import SwiftUI
import WebKit

@main
@MainActor
final class Desktop: NSObject, NSWindowDelegate {
    private let window: NSWindow
    private let tab: BrowserTab

    init(url: URL) throws {
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 900, height: 600),
                          styleMask: [.titled, .closable, .resizable], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        tab = try BrowserTab(url: url)
        super.init()
        window.title = "Blood Native Kit"
        window.delegate = self
        try tab.attach(to: window.contentView!)
    }

    func windowWillClose(_ notification: Notification) {
        NSApp.stop(nil)
    }

    static func main() throws {
        let app = NSApplication.shared
        let check = CommandLine.arguments.dropFirst().first == "--check"
        let address = check ? "about:blank" : CommandLine.arguments.dropFirst().first ?? "https://example.org/"
        guard let url = URL(string: address) else { throw URLError(.badURL) }
        let desktop = try Desktop(url: url)
        if check {
            try desktop.verify()
        } else {
            app.setActivationPolicy(.regular)
            desktop.window.center()
            desktop.window.makeKeyAndOrderFront(nil)
            app.activate()
            app.run()
        }
        try desktop.tab.close()
    }

    /// The check never orders its window onto the user's desktop.
    private func verifyPixels(_ current: BrowserTab, redOnLeft: Bool) throws {
        guard let view = current.view else { preconditionFailure("No live WKWebView") }
        let width = Int(view.bounds.width.rounded()), height = Int(view.bounds.height.rounded())
        precondition(width > 100 && height > 100, "Hosted view has empty or collapsed bounds")
        let left = redOnLeft ? "red" : "blue", right = redOnLeft ? "blue" : "red"
        let expression = """
          (() => {
            document.body.style.cssText = 'margin:0;background:\(left)';
            document.body.innerHTML = '<div style="position:fixed;inset:0 0 0 50%;background:\(right)"></div>';
            return [innerWidth,innerHeight];
          })()
          """
        var result = try current.call("preview_evaluate", ["expression": expression])
        let resizeDeadline = ProcessInfo.processInfo.systemUptime + 4
        while true {
            guard let size = result["value"] as? [Int], size.count == 2 else {
                preconditionFailure("No DOM viewport")
            }
            if abs(size[0] - width) <= 1 && abs(size[1] - height) <= 1 { break }
            precondition(ProcessInfo.processInfo.systemUptime < resizeDeadline, "Native and DOM viewports differ")
            RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.025))
            result = try current.call("preview_evaluate", ["expression": "[innerWidth,innerHeight]"])
        }
        let deadline = ProcessInfo.processInfo.systemUptime + 4
        repeat {
            let png = try current.capturePNG()
            guard let bitmap = NSBitmapImageRep(data: png) else { preconditionFailure("Invalid PNG") }
            let w = bitmap.pixelsWide, h = bitmap.pixelsHigh
            precondition(w >= width - 1 && h >= height - 1 &&
                         abs(w * height - h * width) <= 2 * max(w,h), "Capture does not match mounted viewport")
            func matches(_ x: Int, red: Bool) -> Bool {
                guard let c = bitmap.colorAt(x: x, y: h / 2)?.usingColorSpace(.sRGB) else { return false }
                return c.alphaComponent > 0.9 && c.greenComponent < 0.18 &&
                    (red ? c.redComponent > 0.82 && c.blueComponent < 0.18 :
                           c.blueComponent > 0.82 && c.redComponent < 0.18)
            }
            if matches(w / 4, red: redOnLeft) && matches(3 * w / 4, red: !redOnLeft) { return }
            // WebKit may acknowledge JS before the next composited frame for a hidden window.
            RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.05))
        } while ProcessInfo.processInfo.systemUptime < deadline
        preconditionFailure("Mounted view returned blank or stale pixels")
    }

    private func verifyMount(_ tab: BrowserTab, in host: NSHostingView<BrowserView>) -> WKWebView {
        guard let view = tab.view else { preconditionFailure("Expected a live view") }
        let deadline = ProcessInfo.processInfo.systemUptime + 4
        repeat {
            host.layoutSubtreeIfNeeded()
            if view.isDescendant(of: host) && view.bounds.width > 100 && view.bounds.height > 100 { return view }
            RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.025))
        } while ProcessInfo.processInfo.systemUptime < deadline
        preconditionFailure("SwiftUI did not mount a sized, live view")
    }

    private func verify() throws {
        let tools = try NativeKit.tools()
        precondition(tools.contains { $0["name"] as? String == "film_frames" })
        precondition(tab.view?.superview === window.contentView)
        // Category-only Objective-C methods can silently disappear from a static link.
        // Exercise one unique selector from each of BNKTab(Files) and BNKTab(Network).
        let files = NSSelectorFromString("webView:runOpenPanelWithParameters:initiatedByFrame:completionHandler:")
        let network = NSSelectorFromString("webView:decidePolicyForNavigationAction:decisionHandler:")
        precondition(tab.view?.uiDelegate?.responds(to: files) == true, "Files delegate category missing")
        precondition(tab.view?.navigationDelegate?.responds(to: network) == true, "Network delegate category missing")
        let result = try tab.call("preview_evaluate", ["expression": "(window.bnkMountWitness = 6 * 7)"])
        precondition(result["value"] as? Int == 42)
        try verifyPixels(tab, redOnLeft: true)
        let host = NSHostingView(rootView: BrowserView(tab: tab))
        window.contentView = host
        let view = verifyMount(tab, in: host)
        let witness = try tab.call("preview_evaluate", ["expression": "window.bnkMountWitness"])
        precondition(witness["value"] as? Int == 42, "Reparenting recreated the document")
        try verifyPixels(tab, redOnLeft: false)
        // Switch the representable's tab and require the LIVE view to be replaced,
        // not just a retained WKWebView pointer or the previous tab's screenshot.
        let next = try BrowserTab(url: URL(string: "about:blank")!)
        host.rootView = BrowserView(tab: next)
        let replacement = verifyMount(next, in: host)
        precondition(view.superview == nil && replacement !== view, "SwiftUI retained its old view")
        try verifyPixels(next, redOnLeft: true)
        try next.close()
        precondition(replacement.superview == nil && next.view == nil)
        try tab.close()
        precondition(tab.view == nil && view.superview == nil)
        do {
            _ = try tab.capturePNG()
            preconditionFailure("Closed tab accepted a capture")
        } catch is NativeKitError {}
        print("Desktop embedding passed")
    }
}
