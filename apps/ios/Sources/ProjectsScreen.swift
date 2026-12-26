import SwiftUI

extension Ink {
    static let panel = Color(red: 0.086, green: 0.102, blue: 0.129)
    static let line = Color(red: 0.129, green: 0.153, blue: 0.2)
    static let raised = Color(red: 0.106, green: 0.125, blue: 0.161)
    static let onAccent = Color(red: 0.02, green: 0.07, blue: 0.12)
}

/// The paired app's home: the projects, and one of them pushed over the list.
struct HomeView: View {
    @EnvironmentObject var app: AppState

    var body: some View {
        NavigationStack(path: $app.path) {
            ProjectsScreen(queue: app.queue)
                .navigationDestination(for: String.self) { ProjectScreen(projectID: $0, queue: app.queue) }
        }
    }
}

struct ProjectsScreen: View {
    @EnvironmentObject var app: AppState
    @EnvironmentObject var sends: SendCoordinator
    @ObservedObject var queue: UploadQueue
    @Environment(\.dynamicTypeSize) private var type
    @State private var query = ""
    @State private var searching = false
    @State private var studio = false
    @State private var settings = false
    @State private var naming = false
    @State private var status: AddPhotosView.Purpose?
    @State private var results: ProjectSummary?
    @ScaledMetric(relativeTo: .headline) private var recentWidth = 240.0

    var body: some View {
        let found = ProjectCard.grid(app.projects, query: query)
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                chip
                notices
                ForEach(banners) { banner in
                    Button { open(banner.opens) } label: { PhoneLine(text: banner.line) }
                        .buttonStyle(.plain)
                }
                if query.isEmpty { recentRow }
                if app.projects.isEmpty {
                    if app.unreachable == nil {
                        Text("No projects yet.").font(.callout).foregroundStyle(Ink.dim)
                        Button { naming = true } label: { PrimaryLabel(title: "New project", icon: "plus") }
                    }
                } else {
                    if !found.current.isEmpty { heading("All projects"); grid(found.current) }
                    if !found.archived.isEmpty { heading("Archived"); grid(found.archived) }
                    if found.current.isEmpty && found.archived.isEmpty {
                        Text("No project matches.").font(.callout).foregroundStyle(Ink.dim)
                    }
                }
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 10)
        }
        .background(Ink.bg.ignoresSafeArea())
        .foregroundStyle(.white)
        .navigationTitle("Projects")
        .navigationBarTitleDisplayMode(.inline)
        // In the bar's drawer: the default placement floats the field over the list.
        .searchable(text: $query, isPresented: $searching, placement: .navigationBarDrawer(displayMode: .always),
                    prompt: "Name or tag")
        .refreshable { await app.loadProjects() }
        .toolbar {
            ToolbarItem(placement: .topBarLeading) {
                Button { settings = true } label: { Image(systemName: "gearshape") }.accessibilityLabel("Settings")
            }
            ToolbarItem(placement: .topBarTrailing) {
                Button { naming = true } label: { Image(systemName: "plus") }
                    .accessibilityLabel("New project")
                    .disabled(app.busy || app.unreachable != nil)
            }
        }
        .task {
            await app.refreshProject()
            #if DEBUG
            debugOpen()
            #endif
        }
        .sheet(isPresented: $settings) { SettingsView().environmentObject(app) }
        .sheet(isPresented: $naming) { NewProjectSheet().environmentObject(app) }
        .sheet(item: $status, onDismiss: { Task { await app.refreshProject() } }) {
            AddPhotosView(purpose: $0).environmentObject(app).environmentObject(sends)
        }
        .fullScreenCover(item: $results) { ResultsView(project: $0).environmentObject(app) }
        .confirmationDialog(app.studioName ?? "Studio", isPresented: $studio, titleVisibility: .visible) {
            Button("Pair another Studio") { app.pairAnother() }
        } message: {
            Text("This phone is paired with \(app.studioName ?? "a Studio") at \(app.address)."
                 + (app.isEncrypted ? "" : " The connection is not encrypted.")
                 + " It stays paired until another pairing succeeds.")
        }
    }

    private var chip: some View {
        Button { studio = true } label: {
            HStack(spacing: 8) {
                Circle().fill(app.unreachable == nil ? Ink.truth : Ink.warn).frame(width: 9, height: 9)
                Text([app.studioName ?? "Studio", app.catalog?.name].compactMap { $0 }.joined(separator: " · "))
                    .font(.footnote.weight(.semibold))
                    .multilineTextAlignment(.leading)
                if !app.isEncrypted {
                    Label("not encrypted", systemImage: "lock.open").font(.caption2.weight(.semibold))
                        .foregroundStyle(Ink.warn)
                }
                Image(systemName: "chevron.right").font(.caption2).foregroundStyle(Ink.dim)
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 8)
            .frame(minHeight: 44)
            .background(Ink.panel, in: RoundedRectangle(cornerRadius: 22))
            .overlay(RoundedRectangle(cornerRadius: 22).stroke(Ink.line))
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Studio \(app.studioName ?? ""), catalog \(app.catalog?.name ?? "none"), "
                            + (app.unreachable == nil ? "connected" : "not reachable")
                            + (app.isEncrypted ? "" : ", not encrypted"))
    }

    @ViewBuilder private var notices: some View {
        if let unreachable = app.unreachable {
            MessageLine(text: unreachable)
            Button { studio = true } label: { Label("Pairing", systemImage: "qrcode") }
                .font(.footnote.weight(.semibold))
                .frame(minHeight: 44)
        }
        if app.message != app.unreachable { MessageLine(text: app.message) }
        MessageLine(text: app.catalogNotice)
    }

    private var banners: [WorkBanner] {
        WorkBanner.all(send: sends.record.map(\.state), waiting: queue.waitingByProject(),
                       listed: app.projects.map(\.id))
    }

    private func open(_ target: WorkBanner.Opens) {
        switch target {
        case .send: status = .status
        case .settings: settings = true
        case .project(let id): if let p = app.projects.first(where: { $0.id == id }) { app.enter(p) }
        }
    }

    @ViewBuilder private var recentRow: some View {
        let recent = app.recentProjects
        if !recent.isEmpty {
            heading("Recent")
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(alignment: .top, spacing: 12) {
                    ForEach(recent) { project in
                        card(project, ratio: 16.0 / 9).frame(width: min(recentWidth, 320))
                    }
                }
            }
            .scrollClipDisabled()
        }
    }

    private func grid(_ projects: [ProjectSummary]) -> some View {
        let columns = Array(repeating: GridItem(.flexible(), spacing: 12, alignment: .top),
                            count: type.isAccessibilitySize ? 1 : 2)
        return LazyVGrid(columns: columns, spacing: 12) {
            ForEach(projects) { card($0, ratio: 4.0 / 3) }
        }
    }

    private func card(_ project: ProjectSummary, ratio: CGFloat) -> some View {
        Button { searching = false; app.enter(project) } label: {
            ProjectCardView(project: project, ratio: ratio)
        }
        .buttonStyle(.plain)
        .opacity(app.unreachable == nil ? 1 : 0.5)
    }

    private func heading(_ text: String) -> some View {
        Text(text).font(.title3.weight(.bold)).accessibilityAddTraits(.isHeader)
    }

    #if DEBUG
    /// For simulator checks: `-showProjects`, `-showResults`, `-openProject <id>`, `-search <text>`,
    /// `-newProject`, `-addPhotographs`.
    private func debugOpen() {
        let args = ProcessInfo.processInfo.arguments
        func value(_ flag: String) -> String? {
            args.firstIndex(of: flag).flatMap { $0 + 1 < args.count ? args[$0 + 1] : nil }
        }
        if args.contains("-showProjects") { app.path = [] }
        if let text = value("-search") { query = text; searching = true }
        if args.contains("-newProject") { naming = true }
        if args.contains("-settings") { settings = true }
        if args.contains("-addPhotographs") { status = .photographs }
        if let id = value("-openProject"), let p = app.projects.first(where: { $0.id == id }) { app.enter(p) }
        if args.contains("-showResults") { results = app.projects.first { $0.hasFullPass == true } }
    }
    #endif
}

struct ProjectCardView: View {
    let project: ProjectSummary
    let ratio: CGFloat
    @Environment(\.dynamicTypeSize) private var type

    var body: some View {
        let card = ProjectCard(project)
        VStack(alignment: .leading, spacing: 0) {
            ProjectPicture(project: project, ratio: ratio)
            VStack(alignment: .leading, spacing: 4) {
                // Two lines and a smaller face before any letter is lost; the space is kept for a level row.
                Text(card.name).font(.subheadline.weight(.semibold))
                    .lineLimit(type.isAccessibilitySize ? 20 : 2, reservesSpace: !type.isAccessibilitySize)
                    .minimumScaleFactor(0.8)
                if let line = card.photographs { Text(line).font(.caption).foregroundStyle(Ink.dim) }
                // Kept when there is no mark, so the cards of a row are one height.
                mark(card.mark ?? .fullPass)
                    .opacity(card.mark == nil ? 0 : 1)
            }
            .padding(10)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(Ink.panel)
        .clipShape(RoundedRectangle(cornerRadius: 18))
        .overlay(RoundedRectangle(cornerRadius: 18).stroke(Ink.line))
        .contentShape(RoundedRectangle(cornerRadius: 18))
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(card.spoken)
        .accessibilityAddTraits(.isButton)
    }

    private func mark(_ mark: ProjectCard.Mark) -> some View {
        var low = false
        if case .low = mark { low = true }
        return HStack(spacing: 4) {
            Image(systemName: low ? "exclamationmark.triangle" : "cube")
            Text(mark.words)
        }
        .font(.caption)
        .foregroundStyle(low ? Ink.warn : Ink.truth)
    }
}

/// The Studio's picture of a project, or its initial on a tinted tile.
struct ProjectPicture: View {
    let project: ProjectSummary
    let ratio: CGFloat
    @EnvironmentObject var app: AppState
    @State private var image: UIImage?

    var body: some View {
        Color.clear
            .aspectRatio(ratio, contentMode: .fit)
            .overlay {
                if let image {
                    Image(uiImage: image).resizable().scaledToFill()
                } else {
                    ZStack {
                        Ink.accent.opacity(0.14)
                        Text(ProjectCard(project).initial).font(.largeTitle.weight(.bold)).foregroundStyle(Ink.accent)
                    }
                }
            }
            .clipped()
            .accessibilityHidden(true)
            .task(id: ThumbnailStore.key(project)) {
                let client = app.client
                image = await ThumbnailStore.shared.image(for: project) {
                    guard let client else { throw StudioError.badAddress }
                    return try await client.picture(of: project)
                }
            }
    }
}

struct PrimaryLabel: View {
    let title: String
    let icon: String

    var body: some View {
        Label(title, systemImage: icon)
            .font(.headline)
            .frame(maxWidth: .infinity, minHeight: 54)
            .background(Ink.accent, in: Capsule())
            .foregroundStyle(Ink.onAccent)
    }
}

/// Something the phone holds, tappable to the screen that shows it.
struct PhoneLine: View {
    let text: String

    var body: some View {
        HStack(spacing: 10) {
            Image(systemName: "iphone")
            Text(text).font(.footnote.monospacedDigit()).multilineTextAlignment(.leading)
            Spacer(minLength: 0)
            Image(systemName: "chevron.right").font(.caption)
        }
        .foregroundStyle(Ink.dim)
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
        .frame(maxWidth: .infinity, minHeight: 44)
        .background(Ink.panel, in: RoundedRectangle(cornerRadius: 16))
        .overlay(RoundedRectangle(cornerRadius: 16).stroke(Ink.line))
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }
}

/// A new project; with no name given it is named for today.
struct NewProjectSheet: View {
    @EnvironmentObject var app: AppState
    @Environment(\.dismiss) private var dismiss
    @State private var name = ""
    @State private var today = ProjectName.forToday()

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("Name", text: $name).submitLabel(.done).onSubmit(create)
                        .onChange(of: name) { _, typed in
                            if typed.count > ProjectName.chars { name = String(typed.prefix(ProjectName.chars)) }
                        }
                } footer: {
                    Text("Left empty, it is “\(today)”.")
                }
                Section {
                    Button("Create", action: create).disabled(app.busy)
                    MessageLine(text: app.message)
                }
            }
            .navigationTitle("New project")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } } }
        }
        .presentationDetents([.medium, .large])
    }

    private func create() {
        guard !app.busy else { return }
        let typed = name.trimmingCharacters(in: .whitespaces)
        Task {
            guard let id = await app.createProject(named: typed.isEmpty ? today : typed) else { return }
            dismiss()
            if let made = app.projects.first(where: { $0.id == id }) { app.enter(made) }
        }
    }
}
