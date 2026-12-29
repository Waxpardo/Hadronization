#include "TAxis.h"
#include "TAxisModLab.h"
#include "TCanvas.h"
#include "TColor.h"
#include "TError.h"
#include "TExec.h"
#include "TFile.h"
#include "TGraphErrors.h"
#include "TH1F.h"
#include "THLimitsFinder.h"
#include "TKey.h"
#include "TLatex.h"
#include "TLegend.h"
#include "TLegendEntry.h"
#include "TLine.h"
#include "TNamed.h"
#include "TObjString.h"
#include "TObjArray.h"
#include "TPad.h"
#include "TROOT.h"
#include "TStyle.h"
#include <algorithm>
#include <array>
#include <cctype>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <limits>
#include <map>
#include <memory>
#include <set>
#include <sstream>
#include <stdexcept>
#include <string>
#include <tuple>
#include <vector>

namespace {
std::vector<std::string> Fields(const std::string& line) {
  std::vector<std::string> result;
  std::size_t first = 0;
  while (true) {
    const auto next = line.find('\t', first);
    result.push_back(line.substr(first, next - first));
    if (next == std::string::npos) break;
    first = next + 1;
  }
  return result;
}
void Need(bool condition, const char* message) {
  if (!condition) throw std::runtime_error(message);
}
double Number(std::string& text, bool optional = false) {
  if (optional && text == "-") return std::numeric_limits<double>::quiet_NaN();
  char* end = nullptr;
  const double value = std::strtod(text.c_str(), &end);
  Need(end != text.c_str() && end == text.c_str() + text.size() && std::isfinite(value),
       "invalid finite drawing number");
  // Reconstruct from the value actually consumed, rather than echoing tokens.
  std::ostringstream output;
  output << std::hexfloat << value;
  text = output.str();
  return value;
}
int Integer(const std::string& text) {
  std::size_t used = 0;
  const int value = std::stoi(text, &used);
  Need(used == text.size(), "invalid drawing integer");
  return value;
}
int Color(const std::string& hex) {
  Need(hex.size() == 7 && hex[0] == '#', "invalid RGB identity");
  return TColor::GetColor(hex.c_str());
}
int Marker(const std::string& name) {
  if (name == "filled_circle") return 20;
  if (name == "filled_square") return 21;
  if (name == "filled_up_triangle") return 22;
  if (name == "open_circle") return 24;
  if (name == "none") return 20;
  throw std::runtime_error("invalid marker identity");
}
struct Point {
  std::string semanticId, valueStatus, uncertaintyStatus, reasons;
  int bin;
  double scientificX, x, y, error, binLow, binHigh, supportLow, supportHigh;
  std::string state;
};
struct Series {
  std::string key, tune, color, marker, label, legendLabel, mode, emphasis;
  int lineStyle;
  std::vector<Point> points;
  double displayScale = 1.;
};
struct Guide {
  double x1, x2, y1, y2;
  std::string id, color, label;
  int style;
};
struct Annotation { double x, y, size; std::string text; };
struct Panel {
  std::string id, status, title, xTitle, yTitle, note, reusePanel, reuseTune,
      uncertaintyDisplay;
  bool logY = false, logX = false, categoryDividers = true;
  double xLow = 0, xHigh = 1, yLow = 0, yHigh = 1;
  std::array<double, 4> geometry{}, margins{}, legend{};
  std::vector<Annotation> annotations;
  std::vector<Series> series;
  std::vector<Guide> guides;
  std::vector<std::pair<double, std::string>> ticks;
};
struct Page {
  std::string filename, role, information, title, scientificHeader, styleHeader;
  int textPixels, width, height;
  double headerBottom;
  std::vector<Panel> panels;
};
constexpr double kPaperWidthCentimeters = 18.;
constexpr double kPointsPerCentimeter = 72. / 2.54;
constexpr const char* kClassPatternDigest =
    "class_patterns_sha256=5a9c2d0dee533ae26e1ef1e2e1ea5873976e50696def2d94caf7b3a223df89b0";
constexpr const char* kP1WithheldSeDisclosure =
    "Tune-ratio SE unavailable for unresolved sparse-tail denominators; "
    "see ROOT flags";
double PaperWidthCentimeters(const Page& page) {
  // Full single-trigger species axes use a wider sheet at unchanged font size.
  if (page.filename.find(".trigger-") != std::string::npos)
    return kPaperWidthCentimeters * std::max(1., page.width / 1900.);
  return kPaperWidthCentimeters;
}
double SingleSpeciesWidthScale(const Page& page) {
  return page.filename.find(".trigger-") != std::string::npos
      ? std::min(1., 1900. / page.width) : 1.;
}
double YAxisTickLength(const Page& page) {
  return page.filename.find(".trigger-") != std::string::npos
      ? .015 * SingleSpeciesWidthScale(page) : .03;
}
int BodyTextPixels(const Page& page) {
  const double paperWidthPoints =
      PaperWidthCentimeters(page) * kPointsPerCentimeter;
  return std::max(page.textPixels,
                  static_cast<int>(std::ceil(9. * page.width /
                                             paperWidthPoints)));
}
int PanelLegendTextPixels(const Page& page) {
  return page.role.find("correlations.") == 0
      ? BodyTextPixels(page) + 2 : BodyTextPixels(page);
}
double CategoryHalfWidth(const Page& page) {
  (void)page;
  return .50;
}
bool ActivityEndpoint(const Series& series) {
  return series.mode == "categories" && series.emphasis == "EXTREME";
}
int ScientificLineWidth(const Series& series) {
  return ActivityEndpoint(series) ? 2 : 1;
}
double ScientificMarkerSize(const Series& series, bool dense) {
  if (dense || series.marker == "none") return 0;
  if (series.mode == "categories") {
    if (ActivityEndpoint(series)) return 1.5;
    return series.lineStyle == 1 ? 1.3 : .85;
  }
  return 1.1;
}
int TuneRank(const std::string& label) {
  if (label == "MONASH") return 0;
  if (label == "JUNCTIONS") return 1;
  if (label == "CLOSEPACKING") return 2;
  return 3;
}
std::string TuneDisplayName(const std::string& tune) {
  if (tune == "MONASH") return "Monash";
  if (tune == "JUNCTIONS") return "SJ";
  if (tune == "CLOSEPACKING") return "CP";
  return tune;
}
template <typename T>
void SortTuneSamples(std::vector<std::pair<std::string, T>>& samples) {
  std::stable_sort(samples.begin(), samples.end(),
      [](const auto& left, const auto& right) {
        return TuneRank(left.first) < TuneRank(right.first);
      });
}
int ClassLegendColumns(std::size_t count) {
  return static_cast<int>(std::max<std::size_t>(1,
      std::min<std::size_t>(4, count)));
}
double ClassLegendBottom(std::size_t count) {
  const int columns = ClassLegendColumns(count);
  const int rows = static_cast<int>((count + columns - 1) / columns);
  return .925 - .034 * rows;
}
std::vector<Page> ReadPlan(const std::filesystem::path& path,
                           const std::filesystem::path& record) {
  std::ifstream input(path, std::ios::binary);
  std::ofstream output(record, std::ios::binary | std::ios::trunc);
  Need(bool(input) && bool(output), "cannot open plan/record");
  std::vector<Page> pages;
  std::map<std::string, std::size_t> pageIndex;
  std::map<std::pair<std::string, std::string>, std::size_t> panelIndex;
  std::map<std::tuple<std::string, std::string, std::string>, std::size_t> seriesIndex;
  std::string line;
  Need(bool(std::getline(input, line)), "missing plan header");
  const auto header = Fields(line);
  Need(header.size() == 2 && header[0] == "hadronization_plot_drawing_plan_v10", "plan framing differs");
  output << line << '\n';
  bool ended = false;
  while (std::getline(input, line)) {
    auto f = Fields(line);
    if (f[0] == "END") {
      Need(f.size() == 1, "invalid END");
      ended = true;
      output << "END\n";
      break;
    }
    if (f[0] == "PAGE") {
      Need(f.size() == 13 && !pageIndex.count(f[1]), "page differs");
      Need(std::filesystem::path(f[1]).filename() == f[1] &&
           std::filesystem::path(f[1]).extension() == ".pdf", "unsafe page filename");
      const double headerBottom = Number(f[10]);
      Need(headerBottom > 0 && headerBottom < 1, "invalid title region geometry");
      pageIndex[f[1]] = pages.size();
      pages.push_back({f[1], f[2], f[6], f[7], f[11], f[12], Integer(f[5]),
                       Integer(f[8]), Integer(f[9]), headerBottom, {}});
      Need(pages.back().styleHeader == kClassPatternDigest,
           "class pattern registry digest differs");
    } else {
      Need(f.size() >= 3 && pageIndex.count(f[1]), "unknown page parent");
      Page& page = pages.at(pageIndex.at(f[1]));
      const auto panelKey = std::make_pair(f[1], f[2]);
      if (f[0] == "PANEL") {
        Need(f.size() == 28 && !panelIndex.count(panelKey) &&
             (f[26]=="STANDARD" || f[26]=="CENTERS_ONLY" ||
              f[26]=="DENSE_BAND") &&
             (f[27]=="0" || f[27]=="1"), "panel differs");
        Panel panel;
        panel.id = f[2]; panel.status = f[3]; panel.logY = Integer(f[4]) != 0;
        panel.logX = Integer(f[25]) != 0;
        panel.uncertaintyDisplay=f[26];
        panel.categoryDividers=Integer(f[27]) != 0;
        Need(panel.uncertaintyDisplay ==
             (page.role=="multiplicity.composite" ? "DENSE_BAND" : "STANDARD"),
             "paper uncertainty display identity differs");
        panel.xLow = Number(f[5]); panel.xHigh = Number(f[6]);
        panel.yLow = Number(f[7]); panel.yHigh = Number(f[8]);
        for (int i = 0; i < 4; ++i) {
          panel.geometry[i] = Number(f[9+i]);
          panel.margins[i] = Number(f[17+i]);
          panel.legend[i] = Number(f[21+i]);
        }
        Need(panel.xLow < panel.xHigh && panel.yLow < panel.yHigh &&
             (!panel.logY || panel.yLow > 0) &&
             (!panel.logX || panel.xLow > 0), "invalid zero/log range");
        Need(0 <= panel.geometry[0] && panel.geometry[0] < panel.geometry[2] &&
             panel.geometry[2] <= 1 && 0 <= panel.geometry[1] &&
             panel.geometry[1] < panel.geometry[3] && panel.geometry[3] <= page.headerBottom,
             "clipped title region geometry");
        panel.title = f[13]; panel.xTitle = f[14]; panel.yTitle = f[15]; panel.note = f[16];
        panelIndex[panelKey] = page.panels.size();
        page.panels.push_back(panel);
      } else {
        Need(panelIndex.count(panelKey), "unknown panel parent");
        Panel& panel = page.panels.at(panelIndex.at(panelKey));
        if (f[0] == "ANNOTATION") {
          Need(f.size()==7, "annotation framing differs");
          const double x=Number(f[3]), y=Number(f[4]), size=Number(f[5]);
          Need(x>=0 && x<=1 && y>=0 && y<=1 && size>=10 && size<=100,
               "annotation geometry differs");
          panel.annotations.push_back({x,y,size,f[6]});
        } else if (f[0] == "SERIES") {
          Need(f.size() == 13 &&
               (f[12] == "NORMAL" ||
                (f[12] == "EXTREME" && f[10] == "categories")),
               "series emphasis differs");
          const auto key = std::make_tuple(f[1], f[2], f[3]);
          Need(!seriesIndex.count(key), "duplicate series");
          seriesIndex[key] = panel.series.size();
          panel.series.push_back({f[3], f[4], f[6], f[7], f[9], f[11], f[10], f[12], Integer(f[8]), {}});
        } else if (f[0] == "DISPLAY_SCALE") {
          Need(f.size() == 5 && page.role.rfind("correlations.",0) == 0 &&
                   panel.id.rfind("correlation.compare.",0) != 0,
               "display scale outside absolute correlations");
          const auto key = std::make_tuple(f[1], f[2], f[3]);
          Need(seriesIndex.count(key), "unknown scaled series parent");
          auto& series = panel.series.at(seriesIndex.at(key));
          const double factor = Number(f[4]);
          Need(factor > 0 && factor != 1. && series.displayScale == 1. &&
                   series.points.empty(), "invalid or repeated display scale");
          series.displayScale = factor;
        } else if (f[0] == "POINT") {
          Need(f.size() == 19, "point differs");
          const auto key = std::make_tuple(f[1], f[2], f[3]);
          Need(seriesIndex.count(key), "unknown series parent");
          std::array<double, 8> values{};
          for (int i = 0; i < 8; ++i) values[i] = Number(f[6+i], true);
          Need(!std::isfinite(values[3]) || values[3] >= 0, "negative uncertainty");
          const Series& parent = panel.series.at(seriesIndex.at(key));
          const bool scientificFinite = std::isfinite(values[0]);
          const bool displayFinite = std::isfinite(values[1]);
          Need(scientificFinite == displayFinite,
               "scientific/display coordinate availability differs");
          Need(parent.mode == "categories" ||
                   (!scientificFinite || values[0] == values[1]),
               "noncategorical display coordinate differs from science");
          Need(f[17] == "DRAW" || f[17] == "FLOW_BIN" ||
                   f[17] == "EMPTY_SUPPORT" || f[17] == "MISSING_VALUE" ||
                   f[17] == "LOG_NONPOSITIVE",
               "point drawing state differs");
          Need(f[17] != "DRAW" || (displayFinite && std::isfinite(values[2])),
               "drawable point lacks finite coordinates/value");
          panel.series.at(seriesIndex.at(key)).points.push_back(
              {f[4], f[15], f[16], f[18], Integer(f[5]), values[0],
               values[1], values[2], values[3], values[4], values[5],
               values[6], values[7], f[17]});
        } else if (f[0] == "GUIDE") {
          Need(f.size() == 11, "guide differs");
          panel.guides.push_back({Number(f[4]), Number(f[5]), Number(f[6]), Number(f[7]),
                                   f[3], f[8], f[10], Integer(f[9])});
        } else if (f[0] == "TICK") {
          Need(f.size() == 5, "tick differs");
          panel.ticks.emplace_back(Number(f[3]), f[4]);
        } else if (f[0] == "REUSE") {
          Need(f.size() == 5, "inset reference differs");
          panel.reusePanel = f[3]; panel.reuseTune = f[4];
        } else {
          throw std::runtime_error("unknown drawing record");
        }
      }
    }
    for (std::size_t i = 0; i < f.size(); ++i) output << (i ? "\t" : "") << f[i];
    output << '\n';
  }
  Need(ended && !std::getline(input, line) && !pages.empty(), "plan incomplete/trailing");
  output.flush();
  Need(bool(output), "record flush failed");
  return pages;
}
std::string NumberToken(double value) {
  if (!std::isfinite(value)) return "-";
  std::ostringstream output;
  output << std::hexfloat << value;
  return output.str();
}
std::string CanvasName(const Page& page) {
  const std::string suffix = ".pdf";
  Need(page.filename.size() > suffix.size() &&
       page.filename.substr(page.filename.size() - suffix.size()) == suffix,
       "canvas page filename differs");
  return page.filename.substr(0, page.filename.size() - suffix.size());
}
std::string IndexToken(std::size_t value) {
  std::ostringstream output;
  output << std::setw(3) << std::setfill('0') << value;
  return output.str();
}
std::string SafeToken(const std::string& value) {
  std::string result;
  for (const unsigned char character : value) {
    result.push_back(std::isalnum(character) ? static_cast<char>(character) : '_');
  }
  return result.empty() ? "unnamed" : result;
}
std::string PadName(std::size_t panelIndex, const Panel& panel) {
  return "scientific_pad_p" + IndexToken(panelIndex) + "_" + SafeToken(panel.id);
}
std::string FrameName(std::size_t panelIndex) {
  return "scientific_frame_p" + IndexToken(panelIndex);
}
std::string GraphName(std::size_t panelIndex, std::size_t seriesIndex,
                      const std::string& kind, std::size_t runIndex = 0) {
  std::string result = "scientific_graph_p" + IndexToken(panelIndex) +
                       "_s" + IndexToken(seriesIndex) + "_" + kind;
  if (kind == "line" || kind == "band") result += "_r" + IndexToken(runIndex);
  return result;
}
std::string GraphTitle(const Series& series, const std::string& kind) {
  return kind + ":" + series.tune + ":" + series.key;
}
std::string PageIdentity(const Page& page) {
  std::ostringstream output;
  output << "PAGE\t" << page.role << '\t' << page.filename << '\n';
  output << "STYLE\t" << page.styleHeader << '\n';
  for (const auto& panel : page.panels) {
    output << "PANEL\t" << panel.id << '\t' << panel.status << '\n';
    for (const auto& series : panel.series) {
      output << "SERIES\t" << series.key << '\t' << series.tune << '\t'
             << series.lineStyle << '\t' << series.mode << '\n';
      if (series.displayScale != 1.)
        output << "DISPLAY_SCALE\t" << NumberToken(series.displayScale) << '\n';
      for (const auto& point : series.points) {
        output << "POINT\t" << point.semanticId << '\t' << point.bin << '\t'
               << NumberToken(point.scientificX) << '\t'
               << NumberToken(point.x) << '\t' << NumberToken(point.y) << '\t'
               << NumberToken(point.error) << '\t'
               << NumberToken(point.binLow) << '\t'
               << NumberToken(point.binHigh) << '\t'
               << NumberToken(point.supportLow) << '\t'
               << NumberToken(point.supportHigh) << '\t'
               << point.valueStatus << '\t' << point.uncertaintyStatus << '\t'
               << point.state << '\t' << point.reasons << '\n';
      }
    }
  }
  return output.str();
}
std::string ReadBytes(const std::filesystem::path& path) {
  std::ifstream input(path, std::ios::binary);
  Need(bool(input), "cannot open drawing record");
  std::ostringstream output;
  output << input.rdbuf();
  Need(bool(input) || input.eof(), "cannot read drawing record");
  return output.str();
}
bool Close(double left, double right) {
  return std::isfinite(left) && std::isfinite(right) &&
         std::abs(left - right) <=
             1e-11 * std::max({1.0, std::abs(left), std::abs(right)});
}
bool SameBinary64(double left, double right) {
  std::uint64_t leftBits = 0, rightBits = 0;
  static_assert(sizeof(leftBits) == sizeof(left));
  std::memcpy(&leftBits, &left, sizeof(left));
  std::memcpy(&rightBits, &right, sizeof(right));
  return leftBits == rightBits;
}
bool StoredFloatClose(double left, double right) {
  return std::isfinite(left) && std::isfinite(right) &&
         std::abs(left - right) <=
             1e-6 * std::max({1.0, std::abs(left), std::abs(right)});
}
bool Drawable(const Panel& panel, const Point& point) {
  return point.state == "DRAW" && std::isfinite(point.x) &&
         std::isfinite(point.y) &&
         (!panel.logY || point.y > 0) &&
         (!panel.logX || point.x >= panel.xLow);
}
std::vector<const Series*> SelectedSeries(const Page& page, const Panel& panel,
                                          const std::vector<Page>& pages) {
  std::vector<const Series*> selected;
  if (panel.reusePanel.empty()) {
    for (const auto& series : panel.series) selected.push_back(&series);
    return selected;
  }
  const Panel* source = nullptr;
  for (const Page& other : pages) {
    if (other.role != page.role) continue;
    for (const Panel& candidate : other.panels) {
      if (candidate.id == panel.reusePanel) source = &candidate;
    }
  }
  Need(source != nullptr, "missing inset source panel");
  for (const auto& series : source->series) {
    if (panel.reuseTune == "*" || series.tune == panel.reuseTune)
      selected.push_back(&series);
  }
  return selected;
}
std::vector<double> StatusRailCoordinates(const Page& page, const Panel& panel,
                                          const std::vector<Page>& pages) {
  // The inset repeats the histogram only; its source panel retains all status
  // marks and the page disclosure, without a second rail through class labels.
  if (!panel.reusePanel.empty()) return {};
  // A complete multiplicity campaign can contain thousands of absent tail
  // bins.  A cross for every absent bin aliases into a thick horizontal bar;
  // the exact states remain in the drawing record and numerical ROOT.
  if (page.role == "multiplicity.composite" &&
      page.scientificHeader.empty()) return {};
  std::set<double> unique;
  for (const Series* series : SelectedSeries(page, panel, pages)) {
    for (const Point& point : series->points) {
      if (point.state == "DRAW" || !std::isfinite(point.scientificX) ||
          (page.role.rfind("correlations.",0)==0 &&
           point.state=="LOG_NONPOSITIVE" &&
           panel.id.rfind("correlation.compare.",0)!=0)) continue;
      if (point.scientificX < panel.xLow || point.scientificX > panel.xHigh)
        continue;
      if (panel.logX && point.scientificX <= 0) continue;
      unique.insert(point.scientificX);
    }
  }
  return {unique.begin(), unique.end()};
}
struct ExpectedGraph {
  std::string name, title;
  const Series* series;
  bool dense;
  std::vector<double> x, y, ex, ey;
  bool open = false;

  int marker() const {
    if (!open) return Marker(series->marker);
    // ROOT open counterparts of the paper circle, square and triangle.
    return series->marker == "filled_square" ? 25 :
           series->marker == "filled_up_triangle" ? 26 : 24;
  }
  double markerSize() const {
    if (open && (dense || series->marker == "none")) return .75;
    return ScientificMarkerSize(*series, dense);
  }
};
void AddExpectedPoint(ExpectedGraph& graph, double x, double y,
                      double ex = 0, double ey = 0) {
  graph.x.push_back(x); graph.y.push_back(y);
  graph.ex.push_back(ex); graph.ey.push_back(ey);
}
std::vector<ExpectedGraph> ExpectedGraphs(const Page& page,
                                          const Panel& panel,
                                          const Series& series,
                                          std::size_t panelIndex,
                                          std::size_t seriesIndex) {
  const bool categories = series.mode == "categories";
  const bool histogram = series.mode == "histogram";
  const bool dense = histogram && series.points.size() > 40;
  ExpectedGraph points{GraphName(panelIndex, seriesIndex, "points"),
                       GraphTitle(series, "points"), &series, dense, {}, {}, {}, {}};
  ExpectedGraph open{GraphName(panelIndex, seriesIndex, "open"),
                     GraphTitle(series, "open"), &series, dense, {}, {}, {}, {}, true};
  const auto withoutPrecision = [&](const Point& p) {
    return page.role != "multiplicity.composite" && panel.reusePanel.empty() &&
           (p.uncertaintyStatus == "AVAILABLE_ZERO_DISPERSION" ||
            p.uncertaintyStatus == "WITHHELD_UNCERTAINTY");
  };
  std::vector<ExpectedGraph> runs;
  bool breakRun = true;
  for (const Point& point : series.points) {
    if (!Drawable(panel, point)) {
      breakRun = true;
      continue;
    }
    if (withoutPrecision(point))
      AddExpectedPoint(open, point.x, point.y);
    else
      AddExpectedPoint(points, point.x, point.y, 0,
                       std::isfinite(point.error) ? point.error : 0);
    if (breakRun) {
      const std::size_t runIndex = runs.size();
      runs.push_back({GraphName(panelIndex, seriesIndex, "line", runIndex),
                      GraphTitle(series, "line"), &series, dense,
                      {}, {}, {}, {}});
      breakRun = false;
    }
    ExpectedGraph& line = runs.back();
    if (categories) {
      const bool savedEdges=page.role=="balancing.baryon_meson.all_triggers" &&
          std::isfinite(point.binLow) &&
          std::isfinite(point.binHigh) && point.binLow < point.binHigh;
      AddExpectedPoint(line, savedEdges ? point.binLow :
                       point.x-CategoryHalfWidth(page), point.y);
      AddExpectedPoint(line, savedEdges ? point.binHigh :
                       point.x+CategoryHalfWidth(page), point.y);
      breakRun = true;
    } else if (histogram && std::isfinite(point.binLow) &&
               std::isfinite(point.binHigh)) {
      AddExpectedPoint(line, panel.logX ? std::max(point.binLow, panel.xLow)
                                        : point.binLow, point.y);
      AddExpectedPoint(line, point.binHigh, point.y);
    } else {
      AddExpectedPoint(line, point.x, point.y);
    }
  }
  if (points.x.empty() && open.x.empty()) return {};
  std::vector<ExpectedGraph> result;
  if ((dense || !panel.reusePanel.empty()) &&
      panel.uncertaintyDisplay != "CENTERS_ONLY") {
    bool newBand = true;
    double previousHigh = std::numeric_limits<double>::quiet_NaN();
    for (const Point& point : series.points) {
      if (!Drawable(panel, point) || !std::isfinite(point.error) ||
          !std::isfinite(point.binLow) || !std::isfinite(point.binHigh)) {
        newBand = true;
        continue;
      }
      if (newBand || !Close(previousHigh, point.binLow)) {
        const auto number = result.size();
        result.push_back({GraphName(panelIndex, seriesIndex, "band", number),
                          GraphTitle(series, "band"), &series, true,
                          {}, {}, {}, {}});
        newBand = false;
      }
      auto& band = result.back();
      AddExpectedPoint(band, panel.logX ? std::max(point.binLow, panel.xLow)
                                       : point.binLow, point.y, 0, point.error);
      AddExpectedPoint(band, point.binHigh, point.y, 0, point.error);
      previousHigh = point.binHigh;
    }
  }
  if (series.mode != "points")
    result.insert(result.end(), runs.begin(), runs.end());
  if (!points.x.empty()) result.push_back(std::move(points));
  if (!open.x.empty()) result.push_back(std::move(open));
  if (!panel.reusePanel.empty()) return result;
  if (dense) {
    ExpectedGraph markers{GraphName(panelIndex, seriesIndex, "dense_markers"),
                          GraphTitle(series, "dense_markers"), &series, false,
                          {}, {}, {}, {}};
    std::vector<const Point*> visible;
    for (const auto& point : series.points) {
      if (point.x >= panel.xLow && point.x <= panel.xHigh)
        visible.push_back(&point);
    }
    const std::size_t stride = std::max<std::size_t>(1, visible.size() / 18);
    for (std::size_t index = 0; index < visible.size(); index += stride) {
      const Point& point = *visible[index];
      if (Drawable(panel, point) && !withoutPrecision(point))
        AddExpectedPoint(markers, point.x, point.y);
    }
    result.push_back(std::move(markers));
  }
  return result;
}
void VerifyGraph(const TGraphErrors& actual, const ExpectedGraph& expected, bool inset) {
  Need(actual.GetName() == expected.name &&
       actual.GetTitle() == expected.title,
       "scientific graph identity differs from drawing record");
  Need(actual.GetN() == static_cast<int>(expected.x.size()),
       "scientific graph point count differs from drawing record");
  for (int index = 0; index < actual.GetN(); ++index) {
    double x = 0, y = 0;
    actual.GetPoint(index, x, y);
    Need(SameBinary64(x, expected.x[index]) &&
         SameBinary64(y, expected.y[index]) &&
         SameBinary64(actual.GetErrorX(index), expected.ex[index]) &&
         SameBinary64(actual.GetErrorY(index), expected.ey[index]),
         "scientific graph coordinates/errors differ from drawing record");
  }
  const int expectedColor=Color(expected.series->color);
  if (expected.title.rfind("band:",0)==0) {
    const auto* fill=gROOT->GetColor(actual.GetFillColor());
    const auto* base=gROOT->GetColor(expectedColor);
    Need(fill && base && actual.GetFillStyle()==1001 &&
         StoredFloatClose(fill->GetAlpha(),.12) &&
         StoredFloatClose(fill->GetRed(),base->GetRed()) &&
         StoredFloatClose(fill->GetGreen(),base->GetGreen()) &&
         StoredFloatClose(fill->GetBlue(),base->GetBlue()),
         "scientific error-band fill differs");
  }
  const bool styleMatches=
       actual.GetLineColor() == expectedColor &&
       actual.GetMarkerColor() == expectedColor &&
       actual.GetMarkerStyle() == expected.marker() &&
       StoredFloatClose(actual.GetMarkerSize(), inset ? 0.0 : expected.markerSize()) &&
       actual.GetLineStyle() == expected.series->lineStyle &&
       actual.GetLineWidth() == (inset ? 2 : ScientificLineWidth(*expected.series));
  if (!styleMatches) {
    std::ostringstream message;
    message << "scientific graph style differs from drawing record: "
            << expected.name << " actual=" << actual.GetLineColor() << ","
            << actual.GetMarkerColor() << "," << actual.GetMarkerStyle()
            << "," << actual.GetMarkerSize() << "," << actual.GetLineStyle()
            << "," << actual.GetLineWidth() << " expected=" << expectedColor
            << "," << expectedColor << "," << expected.marker()
            << "," << (inset ? 0.0 : expected.markerSize())
            << "," << expected.series->lineStyle << ","
            << (inset ? 2 : ScientificLineWidth(*expected.series));
    throw std::runtime_error(message.str());
  }
}
struct ExpectedText {
  std::string text;
  double x, y, size, angle;
  int color, align;
};
ExpectedText TextExpectation(const std::string& text, double x, double y,
                             double size, int color = 1, int align = 11,
                             double angle = 0);
ExpectedText PanelLabelText(const Page& page, std::size_t panelIndex);
std::array<double, 4> PanelLabelReservedBox(const Page& page,
                                            std::size_t panelIndex);
std::array<double,4> TextInkBox(const Page& page, const Panel& panel,
                                const ExpectedText& item);

std::string SemanticPanelTitle(const std::string& title) {
  // Publication panel letters are renderer-owned annotations.  Historical
  // drawing records may still carry a leading ``(a) `` title prefix; remove
  // only that exact syntactic form and preserve the particle label verbatim.
  if (title.size() < 4 || title.front() != '(') return title;
  const auto close = title.find(')');
  if (close == std::string::npos || close + 1 >= title.size() ||
      title[close + 1] != ' ' || close == 1)
    return title;
  for (std::size_t index = 1; index < close; ++index)
    if (title[index] < 'a' || title[index] > 'z') return title;
  return title.substr(close + 2);
}

std::string AlphabeticPanelLabel(std::size_t ordinal) {
  std::string letters;
  do {
    letters.push_back(static_cast<char>('a' + ordinal % 26));
    ordinal = ordinal / 26;
    if (ordinal == 0) break;
    --ordinal;
  } while (true);
  std::reverse(letters.begin(), letters.end());
  return letters + ")";
}

struct PanelLabelAssignment {
  std::size_t panelIndex, row, column;
  std::string text;
};

long long PanelGeometryKey(double value) {
  return std::llround(value * 1000000000.);
}

std::vector<PanelLabelAssignment> PanelLabelAssignments(const Page& page) {
  std::vector<std::size_t> indices;
  for (std::size_t index = 0; index < page.panels.size(); ++index)
    if (page.panels[index].reusePanel.empty()) indices.push_back(index);
  std::sort(indices.begin(), indices.end(), [&](std::size_t left,
                                                std::size_t right) {
    const Panel& a = page.panels[left];
    const Panel& b = page.panels[right];
    return std::make_tuple(-PanelGeometryKey(a.geometry[3]),
                           PanelGeometryKey(a.geometry[0]),
                           -PanelGeometryKey(a.geometry[1]),
                           PanelGeometryKey(a.geometry[2]), a.id) <
           std::make_tuple(-PanelGeometryKey(b.geometry[3]),
                           PanelGeometryKey(b.geometry[0]),
                           -PanelGeometryKey(b.geometry[1]),
                           PanelGeometryKey(b.geometry[2]), b.id);
  });
  std::vector<PanelLabelAssignment> result;
  long long previousTop = std::numeric_limits<long long>::min();
  long long previousLeft = std::numeric_limits<long long>::min();
  std::size_t row = 0, column = 0;
  for (std::size_t ordinal = 0; ordinal < indices.size(); ++ordinal) {
    const std::size_t index = indices[ordinal];
    const Panel& panel = page.panels[index];
    const long long top = PanelGeometryKey(panel.geometry[3]);
    const long long left = PanelGeometryKey(panel.geometry[0]);
    if (ordinal == 0 || top != previousTop) {
      if (ordinal != 0) ++row;
      column = 0;
      previousLeft = std::numeric_limits<long long>::min();
    } else {
      ++column;
    }
    Need(left > previousLeft,
         "panel label geometry is duplicated or not row-addressable");
    result.push_back({index, row, column, AlphabeticPanelLabel(ordinal)});
    previousTop = top;
    previousLeft = left;
  }
  Need(result.size() == indices.size(), "panel label census differs");
  return result;
}

int PanelLabelPixels(const Page& page, const Panel& panel) {
  const double panelPixelHeight =
      page.height * (panel.geometry[3] - panel.geometry[1]);
  // A full body-text label is appropriate for ordinary panels.  Very short
  // ratio pads need a compact but still publication-readable label so that
  // the letter does not consume most of the scientific frame.
  const int shortPanelPixels =
      std::max(24, static_cast<int>(std::lround(.085 * panelPixelHeight)));
  return std::min(BodyTextPixels(page) + 1, shortPanelPixels);
}

double PanelLabelLeftInsetPixels(const Page& page) {
  // TGaxis paints a vertical-axis tick with NDC length equal to the axis
  // length times its tick size.  Reserve that actual envelope plus a small
  // typographic gap, rather than a detached fixed 64-pixel gutter.  Use the
  // largest requirement on the page so labels in stacked panels align.
  double inset = 0.;
  for (const auto& panel : page.panels) {
    if (!panel.reusePanel.empty()) continue;
    const double width = page.width * (panel.geometry[2] - panel.geometry[0]);
    const double tick = YAxisTickLength(page) *
        (1. - panel.margins[2] - panel.margins[3]) * width;
    inset = std::max(inset, tick + .15 * PanelLabelPixels(page, panel) + 1.);
  }
  return inset;
}

ExpectedText BasePanelLabelText(const Page& page, std::size_t panelIndex) {
  const Panel& panel = page.panels.at(panelIndex);
  Need(panel.reusePanel.empty(), "subordinate inset acquired a panel label");
  const auto assignments = PanelLabelAssignments(page);
  const auto assignment = std::find_if(
      assignments.begin(), assignments.end(), [&](const auto& item) {
        return item.panelIndex == panelIndex;
      });
  Need(assignment != assignments.end(), "main panel label is absent");
  const int pixels = PanelLabelPixels(page, panel);
  const double width = page.width * (panel.geometry[2] - panel.geometry[0]);
  const double height = page.height * (panel.geometry[3] - panel.geometry[1]);
  const double verticalGap = .25 * pixels / height;
  // The page-wide physical inset preserves alignment across columns and
  // rows without depending on data density or allowing the label to roam.
  const double x = panel.margins[0] + PanelLabelLeftInsetPixels(page) / width;
  const double xTickLength =
      page.role == "multiplicity.composite" ? .025 : .03;
  // The publication convention is one frame-relative upper-left anchor for
  // every main panel.  Role-specific lower, centre and right exceptions make
  // otherwise parallel pages difficult to scan and are deliberately absent.
  const double y = 1 - panel.margins[3] - xTickLength - verticalGap;
  const int align = 13;
  const double conservativeWidth = 1.20 * pixels / width;
  const double conservativeHeight = 1.00 * pixels / height;
  const int horizontalAlign = align / 10;
  const int verticalAlign = align % 10;
  const double left = horizontalAlign == 1 ? x :
      horizontalAlign == 2 ? x - conservativeWidth / 2. :
      x - conservativeWidth;
  const double right = horizontalAlign == 1 ? x + conservativeWidth :
      horizontalAlign == 2 ? x + conservativeWidth / 2. : x;
  const double bottom = verticalAlign == 1 ? y :
      verticalAlign == 2 ? y - conservativeHeight / 2. :
      y - conservativeHeight;
  const double top = verticalAlign == 1 ? y + conservativeHeight :
      verticalAlign == 2 ? y + conservativeHeight / 2. : y;
  const double yTickExtent = YAxisTickLength(page) *
      (1. - panel.margins[2] - panel.margins[3]);
  Need(left > panel.margins[0] + yTickExtent &&
       right < 1 - panel.margins[1] &&
       bottom > panel.margins[2] && top < 1 - panel.margins[3] &&
       top < 1 - panel.margins[3] - xTickLength,
       "panel label ink is not clear of the frame tick envelope");
  return TextExpectation(assignment->text, x, y, pixels, 1, align);
}
std::size_t PanelIndex(const Page& page, const Panel& panel) {
  for (std::size_t index = 0; index < page.panels.size(); ++index)
    if (&page.panels[index] == &panel) return index;
  throw std::runtime_error("panel is not owned by page");
}
std::array<double, 4> PanelLabelBox(const Page& page, const Panel& panel,
                                   const ExpectedText& label) {
  const double width = page.width * (panel.geometry[2] - panel.geometry[0]);
  const double height = page.height * (panel.geometry[3] - panel.geometry[1]);
  // One physical clearance margin surrounds a compact bound for the two
  // painted glyphs (for example "a)").  ROOT markup source length is not a
  // proxy for visible ink.
  const double horizontalGap = .12 * label.size / width;
  const double verticalGap = .12 * label.size / height;
  const double inkWidth = .60 * label.size * label.text.size() / width;
  const double inkHeight = 1.00 * label.size / height;
  return {label.x - horizontalGap, label.y - inkHeight - verticalGap,
          label.x + inkWidth + horizontalGap, label.y + verticalGap};
}
bool BoxesOverlap(const std::array<double, 4>& left,
                  const std::array<double, 4>& right) {
  return left[0] < right[2] && left[2] > right[0] &&
         left[1] < right[3] && left[3] > right[1];
}
std::array<double, 4> LegendBoxClearingPanelLabel(
    const Page& page, const Panel& panel, std::size_t panelIndex,
    std::array<double, 4> box) {
  const auto label = PanelLabelReservedBox(page, panelIndex);
  if (!BoxesOverlap(box, label)) return box;
  const double width = box[2] - box[0], height = box[3] - box[1];
  const double pixelWidth =
      page.width * (panel.geometry[2] - panel.geometry[0]);
  const double pixelHeight =
      page.height * (panel.geometry[3] - panel.geometry[1]);
  const double gapX = .35 * (BodyTextPixels(page) + 1) / pixelWidth;
  const double gapY = .25 * (BodyTextPixels(page) + 1) / pixelHeight;
  const double right = 1 - panel.margins[1] - .03;
  const double shiftedLeft = label[2] + gapX;
  if (shiftedLeft + width < right)
    return {shiftedLeft, box[1], shiftedLeft + width, box[3]};
  const double shiftedTop = label[1] - gapY;
  const double shiftedBottom = shiftedTop - height;
  Need(shiftedBottom > panel.margins[2] + .03,
       "scientific legend cannot clear upper-left panel label");
  return {box[0], shiftedBottom, box[2], shiftedTop};
}
std::array<double, 4> PanelScientificLegendBox(
    const Page& page, const Panel& panel, std::size_t panelIndex) {
  return LegendBoxClearingPanelLabel(page, panel, panelIndex, panel.legend);
}
ExpectedText TextExpectation(const std::string& text, double x, double y,
                             double size, int color, int align,
                             double angle) {
  return {text, x, y, size, angle, color, align};
}
bool PanelHasDrawing(const Page& page, const Panel& panel,
                     const std::vector<Page>& pages,
                     std::size_t panelIndex) {
  const auto selected = SelectedSeries(page, panel, pages);
  for (std::size_t seriesIndex = 0; seriesIndex < selected.size(); ++seriesIndex) {
    if (!ExpectedGraphs(page, panel, *selected[seriesIndex], panelIndex,
                        seriesIndex).empty())
      return true;
  }
  return false;
}
bool CategoricalAxis(const Page& page, const Panel& panel) {
  // Identity is the scientific role, independent of hidden upper-pad labels.
  return page.role.find("balancing.") == 0 && panel.reusePanel.empty();
}
bool SpeciesCategoryAxis(const Page& page) {
  return page.role == "balancing.trigger_comparison" ||
         page.role == "balancing.baryon_meson.all_triggers" ||
         page.role.rfind("balancing.integrated.", 0) == 0 ||
         page.role.rfind("balancing.activity.", 0) == 0;
}
bool RotateCategoryLabels(const Page& page, const Panel& panel) {
  return panel.ticks.size() >= 5 && !SpeciesCategoryAxis(page) &&
         page.role.rfind("correlations.", 0) != 0;
}
bool SharedXTitle(const Page& page) {
  return page.role.rfind("correlations.", 0) == 0 ||
         page.role == "balancing.baryon_meson.activity" ||
         SpeciesCategoryAxis(page);
}
bool SharedStackYTitle(const Page& page, const Panel& panel) {
  return (page.panels.size() == 8 ||
          (page.panels.size() == 4 &&
           page.role.rfind("balancing.activity.", 0) == 0 &&
           page.filename.find(".trigger-") != std::string::npos)) &&
         page.role.rfind("balancing.", 0) == 0 &&
         panel.id.rfind("upper.", 0) == 0;
}
bool SharedRightAxis(const Panel& panel) {
  return panel.geometry[0] > 0 && panel.margins[0] == 0.;
}
double PanelTitleX(const Panel& panel) {
  return panel.margins[0] + (SharedRightAxis(panel) ? .025 : 0.);
}
double JoinedEndLabelOffset(const Page& page, const Panel& panel, double x) {
  if (page.role.rfind("correlations.", 0) != 0) return 0.;
  const double width = (panel.geometry[2]-panel.geometry[0])*page.width;
  const double clearance = 1.35*BodyTextPixels(page)/width;
  if (SharedRightAxis(panel) && SameBinary64(x, panel.xLow)) return clearance;
  if (panel.margins[1] == 0. && panel.geometry[2] < 1. &&
      SameBinary64(x, panel.xHigh)) return -clearance;
  return 0.;
}
double StatusRailY(const Page& page, const Panel& panel) {
  const bool extendedSpecies = panel.ticks.size() > 5 &&
      (page.role.rfind("balancing.integrated.", 0) == 0 ||
       page.role.rfind("balancing.activity.", 0) == 0);
  // Keep status markers above the frame edge, clear of particle typography.
  if (extendedSpecies) {
    const double height = (panel.geometry[3]-panel.geometry[1])*page.height;
    return panel.margins[2] + .75*BodyTextPixels(page)/height;
  }
  return std::max(.03, panel.margins[2] - .005);
}
std::vector<ExpectedText> StateGlyphTexts(
    const Page& page, const Panel& panel, const std::vector<Page>& pages) {
  if (!panel.reusePanel.empty()) return {};
  // Missing/withheld uncertainties remain explicit in the numerical ROOT and
  // drawing record. Question-mark glyphs obscure the compact paper ratio
  // panel and do not add a scientific coordinate.
  if (page.role == "multiplicity.composite" &&
      page.scientificHeader.empty()) return {};
  // Production balancing pages retain exact per-point uncertainty states and
  // reasons in the drawing record; manuscript captions explain their display.
  if (page.role.rfind("balancing.", 0) == 0 &&
      page.scientificHeader.empty()) return {};
  // G9 ratio pages can contain many unresolved-reference bins.  Per-point
  // question marks obscure the curve; the numerical output and drawing record
  // retain the same explicit uncertainty state and reason.
  if (page.role == "spectra.signed_heavy") return {};
  std::vector<ExpectedText> result;
  std::set<std::pair<int,int>> occupied;
  const double frameWidth = 1 - panel.margins[0] - panel.margins[1];
  const double frameHeight = 1 - panel.margins[2] - panel.margins[3];
  const auto panelLabel =
      PanelLabelReservedBox(page, PanelIndex(page, panel));
  const double pixelWidth =
      page.width * (panel.geometry[2] - panel.geometry[0]);
  const double pixelHeight =
      page.height * (panel.geometry[3] - panel.geometry[1]);
  const double clearanceX = .12 * BodyTextPixels(page) / pixelWidth;
  const double clearanceY = .12 * BodyTextPixels(page) / pixelHeight;
  const auto insideFrame = [&](const ExpectedText& item) {
    const auto box = TextInkBox(page, panel, item);
    return box[0] > panel.margins[0] &&
           box[2] < 1 - panel.margins[1] &&
           box[1] > panel.margins[2] &&
           box[3] < 1 - panel.margins[3];
  };
  const auto clearOfPanelLabel = [&](const ExpectedText& item) {
    return !BoxesOverlap(TextInkBox(page, panel, item), panelLabel);
  };
  for (const Series* series : SelectedSeries(page, panel, pages)) {
    for (const Point& point : series->points) {
      if (!Drawable(panel, point) || point.x < panel.xLow ||
          point.x > panel.xHigh || point.y < panel.yLow ||
          point.y > panel.yHigh) continue;
      if (std::isfinite(point.error)) continue;
      const double fx = panel.logX ?
          std::log(point.x / panel.xLow) /
              std::log(panel.xHigh / panel.xLow) :
          (point.x - panel.xLow) / (panel.xHigh - panel.xLow);
      const double fy = panel.logY ?
          std::log(point.y / panel.yLow) /
              std::log(panel.yHigh / panel.yLow) :
          (point.y - panel.yLow) / (panel.yHigh - panel.yLow);
      ExpectedText glyph = TextExpectation(
          "?", panel.margins[0] + frameWidth * fx +
                   (fx > .90 ? -.018 : .011),
          panel.margins[2] + frameHeight * fy +
                   (fy > .90 ? -.018 : .015),
          std::max(13, BodyTextPixels(page) - 2), kGray + 2);
      if (!clearOfPanelLabel(glyph)) {
        const auto box = TextInkBox(page, panel, glyph);
        std::vector<ExpectedText> candidates;
        ExpectedText right = glyph;
        right.x += panelLabel[2] - box[0] + clearanceX;
        candidates.push_back(right);
        ExpectedText down = glyph;
        down.y -= box[3] - panelLabel[1] + clearanceY;
        candidates.push_back(down);
        ExpectedText left = glyph;
        left.x -= box[2] - panelLabel[0] + clearanceX;
        candidates.push_back(left);
        ExpectedText up = glyph;
        up.y += panelLabel[3] - box[1] + clearanceY;
        candidates.push_back(up);
        const auto replacement = std::find_if(
            candidates.begin(), candidates.end(), [&](const auto& candidate) {
              return insideFrame(candidate) && clearOfPanelLabel(candidate);
            });
        Need(replacement != candidates.end(),
             "uncertainty-status glyph cannot clear upper-left panel label");
        glyph = *replacement;
      }
      if (!occupied.emplace(std::lround(glyph.x*24),
                            std::lround(glyph.y*20)).second)
        continue;
      result.push_back(glyph);
    }
  }
  return result;
}
double PanelXCoordinate(const Panel& panel, double value) {
  const double fraction = panel.logX ?
      std::log(std::max(value,panel.xLow)/panel.xLow) /
          std::log(panel.xHigh/panel.xLow) :
      (value-panel.xLow)/(panel.xHigh-panel.xLow);
  return panel.margins[0]+fraction*(1-panel.margins[0]-panel.margins[1]);
}
double PanelYCoordinate(const Panel& panel, double value) {
  const double fraction = panel.logY ?
      std::log(std::max(value,panel.yLow)/panel.yLow) /
          std::log(panel.yHigh/panel.yLow) :
      (value-panel.yLow)/(panel.yHigh-panel.yLow);
  return panel.margins[2]+fraction*(1-panel.margins[2]-panel.margins[3]);
}
double TLatexVisibleUnits(const std::string& text) {
  double units=0;
  for (std::size_t index=0;index<text.size();) {
    const char character=text[index];
    if (character=='#') {
      ++index;
      const std::size_t begin=index;
      while (index<text.size() &&
             std::isalpha(static_cast<unsigned char>(text[index]))) ++index;
      const std::string command=text.substr(begin,index-begin);
      if (command!="bar" && command!="hat" && command!="tilde" &&
          command!="vec" && command!="it" && command!="bf" &&
          command!="font" && command!="scale" && command!="lower")
        units+=1.;
      continue;
    }
    if (character=='{' || character=='}' || character=='_' || character=='^') {
      ++index;
      continue;
    }
    units+=std::isspace(static_cast<unsigned char>(character)) ? .45 : 1.;
    ++index;
  }
  return std::max(1.,units);
}
std::vector<std::array<double,4>> PanelAnnotationBoxes(
    const Page& page, const Panel& panel) {
  const double width=page.width*(panel.geometry[2]-panel.geometry[0]);
  const double height=page.height*(panel.geometry[3]-panel.geometry[1]);
  std::vector<std::array<double,4>> result;
  for (const auto& item : panel.annotations) {
    const double textWidth=std::min(
        .56,.62*item.size*TLatexVisibleUnits(item.text)/width);
    result.push_back({item.x,item.y-.30*item.size/height,
                      item.x+textWidth,item.y+item.size/height});
  }
  return result;
}
std::vector<std::array<double,4>> PanelDataBoxes(
    const Page& page, const Panel& panel, std::size_t panelIndex) {
  const double width=page.width*(panel.geometry[2]-panel.geometry[0]);
  const double height=page.height*(panel.geometry[3]-panel.geometry[1]);
  // Bound the visible marker/line ink, then add one physical clearance
  // margin.  Reusing a full text-em on each side produced large, unreadable
  // log-range expansions for tiny scientific glyphs.
  std::vector<std::array<double,4>> result;
  for (std::size_t seriesIndex=0;seriesIndex<panel.series.size();++seriesIndex) {
    const auto graphs=ExpectedGraphs(
        page,panel,panel.series[seriesIndex],panelIndex,seriesIndex);
    for (const auto& graph : graphs) {
      const bool connected=graph.title.rfind("line:",0)==0 ||
                           graph.title.rfind("band:",0)==0;
      const double ink=(connected || graph.series->marker=="none" ? .06 : .22)*
          BodyTextPixels(page);
      const double clearance=.12*BodyTextPixels(page);
      const double gapX=(ink+clearance)/width;
      const double gapY=(ink+clearance)/height;
      for (std::size_t index=0;index<graph.x.size();++index) {
        const double low=graph.y[index]-graph.ey[index];
        const double high=graph.y[index]+graph.ey[index];
        const bool pointVisible=graph.x[index]>=panel.xLow &&
            graph.x[index]<=panel.xHigh && high>=panel.yLow &&
            low<=panel.yHigh && (!panel.logY || high>0);
        const double x=PanelXCoordinate(
            panel,std::clamp(graph.x[index],panel.xLow,panel.xHigh));
        if (pointVisible)
          result.push_back({x-gapX,
              PanelYCoordinate(panel,std::max(low,panel.yLow))-gapY,
              x+gapX,
              PanelYCoordinate(panel,std::min(high,panel.yHigh))+gapY});
        // Marker/error graphs are drawn with P/PZ/PX and therefore do not
        // connect adjacent categorical points.  Only reserve inter-point
        // occupancy for the primitives ROOT actually draws continuously.
        if (index==0 || !connected) continue;
        const double previousLow=graph.y[index-1]-graph.ey[index-1];
        const double previousHigh=graph.y[index-1]+graph.ey[index-1];
        const double xLow=std::min(graph.x[index-1],graph.x[index]);
        const double xHigh=std::max(graph.x[index-1],graph.x[index]);
        const double yLow=std::min(previousLow,low);
        const double yHigh=std::max(previousHigh,high);
        if (xHigh<panel.xLow || xLow>panel.xHigh || yHigh<panel.yLow ||
            yLow>panel.yHigh || (panel.logY && yHigh<=0)) continue;
        result.push_back({
            PanelXCoordinate(panel,std::max(xLow,panel.xLow))-gapX,
            PanelYCoordinate(panel,std::max(yLow,panel.yLow))-gapY,
            PanelXCoordinate(panel,std::min(xHigh,panel.xHigh))+gapX,
            PanelYCoordinate(panel,std::min(yHigh,panel.yHigh))+gapY});
      }
    }
  }
  return result;
}
std::array<double,4> TextInkBox(const Page& page, const Panel& panel,
                                const ExpectedText& item) {
  const double width=page.width*(panel.geometry[2]-panel.geometry[0]);
  const double height=page.height*(panel.geometry[3]-panel.geometry[1]);
  const double clearance=.12*item.size;
  const double inkWidth=.60*item.size*TLatexVisibleUnits(item.text)/width;
  const double inkHeight=1.00*item.size/height;
  return {item.x-clearance/width,
          item.y-.30*item.size/height-clearance/height,
          item.x+inkWidth+clearance/width,
          item.y+inkHeight+clearance/height};
}
ExpectedText PanelLabelText(const Page& page, std::size_t panelIndex) {
  return BasePanelLabelText(page,panelIndex);
}
std::array<double,4> PanelLabelReservedBox(const Page& page,
                                           std::size_t panelIndex) {
  const Panel& panel=page.panels.at(panelIndex);
  return PanelLabelBox(page,panel,PanelLabelText(page,panelIndex));
}
void VerifyPanelLabelContentClearance(
    const Page& page, const Panel& panel, const std::vector<Page>& pages,
    std::size_t panelIndex) {
  if (!panel.reusePanel.empty()) return;
  const auto label=PanelLabelReservedBox(page,panelIndex);
  for (const auto& box : PanelAnnotationBoxes(page,panel))
    if (BoxesOverlap(label,box))
      throw std::runtime_error(
          "upper-left panel label overlaps scientific annotation: "+
          page.filename+" "+panel.id);
  for (const auto& box : PanelDataBoxes(page,panel,panelIndex))
    if (BoxesOverlap(label,box))
      throw std::runtime_error(
          "upper-left panel label overlaps scientific data or error envelope: "+
          page.filename+" "+panel.id+" label=["+
          NumberToken(label[0])+","+NumberToken(label[1])+","+
          NumberToken(label[2])+","+NumberToken(label[3])+"] data=["+
          NumberToken(box[0])+","+NumberToken(box[1])+","+
          NumberToken(box[2])+","+NumberToken(box[3])+"]");
  for (const auto& item : StateGlyphTexts(page,panel,pages))
    if (BoxesOverlap(label,TextInkBox(page,panel,item)))
      throw std::runtime_error(
          "upper-left panel label overlaps uncertainty-status glyph: "+
          page.filename+" "+panel.id);
}
std::vector<double> CategoryCenters(const Panel& panel) {
  std::set<double> centers;
  for (const auto& series : panel.series)
    for (const auto& point : series.points)
      if (std::isfinite(point.scientificX) &&
          point.scientificX >= panel.xLow &&
          point.scientificX <= panel.xHigh)
        centers.insert(point.scientificX);
  return {centers.begin(), centers.end()};
}
std::vector<double> CategoryBoundaries(const Panel& panel) {
  std::set<double> boundaries;
  for (double center : CategoryCenters(panel)) {
    boundaries.insert(center - .5);
    boundaries.insert(center + .5);
  }
  return {boundaries.begin(), boundaries.end()};
}
std::vector<ExpectedText> InsetClassTexts(const Page& page,
                                          const Panel& panel) {
  if (page.role != "multiplicity.composite" ||
      panel.id != "inset.monash_boundaries") return {};
  std::vector<const Guide*> labels;
  for (const auto& guide : panel.guides)
    if (guide.id.rfind("class.", 0) == 0 && !guide.label.empty())
      labels.push_back(&guide);
  const bool partialSample =
      page.scientificHeader == "TEST_ONLY / SYNTHETIC / PARTIAL_SAMPLE";
  Need(partialSample ? labels.size() <= 11 : labels.size() == 11,
       "P1 inset eleven labelled classes absent");
  std::vector<ExpectedText> result;
  const double frameWidth = 1 - panel.margins[0] - panel.margins[1];
  for (std::size_t index = 0; index < labels.size(); ++index) {
    const Guide& guide = *labels[index];
    Need(guide.x2 > guide.x1 && !guide.label.empty() &&
         guide.label.back() == '%' &&
         guide.label.find('[') == std::string::npos,
         "P1 inset percentile slice label differs");
    const double low = std::max(guide.x1, panel.xLow);
    const double high = std::min(guide.x2, panel.xHigh);
    if (high <= low) continue;
    const double center = std::sqrt(low * high);
    const double x = panel.margins[0] + frameWidth *
        std::log(center / panel.xLow) / std::log(panel.xHigh / panel.xLow);
    // Place centered vertical labels 20% up the logarithmic frame,
    // at each interval's geometric center. Intervals remain numerics-owned.
    result.push_back(TextExpectation(guide.label, x,
        panel.margins[2] + .20*(1-panel.margins[2]-panel.margins[3]),
        .048*(panel.geometry[3]-panel.geometry[1])*page.height, 1, 22, 90));
  }
  return result;
}
std::vector<std::string> P1InformationLines(const Page& page) {
  if (page.role != "multiplicity.composite") return {};
  const auto titleSplit = page.title.find("; ");
  const auto selectionSplit = page.information.find("; ");
  Need(titleSplit != std::string::npos &&
       selectionSplit != std::string::npos,
       "P1 information cannot be arranged beside the tune key");
  const std::string selection = page.information.substr(selectionSplit + 2);
  const auto etaSplit = selection.find(", |#eta|");
  Need(etaSplit != std::string::npos,
       "P1 charged-light selection cannot be split into lines");
  const std::string population = page.information.substr(0, selectionSplit);
  Need(population ==
           "#it{N}_{ch}: Charged primaries, heavy flavour excluded",
       "P1 charged-primary population caption differs");
  return {"#bf{" + page.title.substr(0, titleSplit) + "}",
          page.title.substr(titleSplit + 2),
          selection.substr(0, etaSplit) + ", " +
              selection.substr(etaSplit + 2),
          "Charged primaries",
          "heavy flavour excluded"};
}
std::vector<std::string> StatusNoteLines(const std::string& note) {
  std::vector<std::string> result;
  std::size_t start=0;
  while (start<note.size()) {
    const auto split=note.find("; ",start);
    result.push_back(note.substr(start,
        split==std::string::npos ? split : split-start));
    if (split==std::string::npos) break;
    start=split+2;
  }
  return result;
}
double BlankStatusY(const Page& page, const Panel& panel) {
  if (page.role=="spectra.signed_heavy" && panel.id=="g9.ratio")
    return .78;
  return page.role.rfind("balancing.",0)==0 &&
         panel.id.rfind("lower.",0)==0 ? .82 : .54;
}
double BlankNoteY(const Page& page, const Panel& panel) {
  if (page.role=="spectra.signed_heavy" && panel.id=="g9.ratio")
    return .59;
  return page.role.rfind("balancing.",0)==0 &&
         panel.id.rfind("lower.",0)==0 ? .55 : .46;
}
double BlankNoteStep(const Page& page, const Panel& panel) {
  // The G9 ratio pad is shorter than the absolute pad; keep complete status
  // reasons clear of each other and the x axis at publication size.
  return page.role=="spectra.signed_heavy" && panel.id=="g9.ratio"
             ? .10 : .045;
}
// This information column and the tune key occupy disjoint horizontal bands.
// Keep the complete charged-activity caption in the typed page information;
// these shorter lines fit beside the three-entry legend at publication width.
constexpr double P1InformationX = .50;
constexpr std::array<double, 5> kP1InformationY = {{.835, .810, .785, .760, .735}};
constexpr std::array<int, 5> kP1InformationPixels = {{20, 17, 16, 15, 15}};
int CategoryTextPixels(const Page& page) {
  if (page.role == "balancing.baryon_meson.all_triggers") return 42;
  if (page.role == "balancing.trigger_comparison") return BodyTextPixels(page);
  if (!SpeciesCategoryAxis(page)) return BodyTextPixels(page);
  const double points = page.filename.find(".trigger-") == std::string::npos ? 12. : 10.;
  return std::max(BodyTextPixels(page), static_cast<int>(std::ceil(
      points * page.width / (PaperWidthCentimeters(page) * kPointsPerCentimeter))));
}
double CategoryLabelY(const Page& page, const Panel& panel) {
  if (page.role == "balancing.trigger_comparison") return .175;
  if (SpeciesCategoryAxis(page)) {
    // Use a common letter baseline, independent of bars and scripts.
    const double height = (panel.geometry[3]-panel.geometry[1])*page.height;
    return panel.margins[2] - 1.50*CategoryTextPixels(page)/height;
  }
  return panel.margins[2] -
      (page.role == "balancing.baryon_meson.activity" ? .015 : .025);
}
double PanelTitleY(const Page& page, const Panel& panel) {
  if (page.role=="balancing.baryon_meson.activity" &&
      panel.id.rfind("upper.",0)==0) {
    const double ph=page.height*(panel.geometry[3]-panel.geometry[1]);
    return 1-panel.margins[3]+.55*BodyTextPixels(page)/ph;
  }
  if (page.role.rfind("correlations.",0)==0) {
    const double ph=page.height*(panel.geometry[3]-panel.geometry[1]);
    return 1-panel.margins[3]+
        (panel.id.rfind("correlation.main.",0)==0 ? 1.25 : .35)*BodyTextPixels(page)/ph;
  }
  if (panel.margins[3] > .25 || page.role.rfind("correlations.", 0) == 0)
    return 1 - panel.margins[3] + .035;
  if (page.role.rfind("balancing.integrated.", 0) == 0 &&
      panel.id.rfind("upper.", 0) == 0)
    return 1 - panel.margins[3] + .035;
  return .94;
}
double CategoricalXTitleY(const Page& page) {
  if (page.role == "balancing.baryon_meson.all_triggers") return .050;
  if (page.role.rfind("balancing.integrated.", 0) == 0) return .120;
  if (page.role.rfind("balancing.activity.", 0) == 0) return .105;
  return .075;
}
bool PreserveJoinedLogLabels(const Page& page, const Panel& panel) {
  return page.role.rfind("balancing.", 0) == 0 &&
         page.role.size() >= 6 &&
         page.role.compare(page.role.size() - 6, 6, ".charm") == 0 &&
         panel.id.rfind("upper.", 0) == 0 && panel.logY;
}
struct YAxisLabelPolicy {
  bool suppressFirst = false;
  bool suppressLast = false;
  int optimizedAnchors = -1;
};
int YAxisDivisions(const Page& page, const Panel& panel, bool inset) {
  if (inset) return 503;
  if (page.role == "multiplicity.composite" && panel.id == "upper.distribution")
    return 509;
  const bool ratio = panel.id.rfind("lower.", 0) == 0 ||
      panel.id == "g9.ratio" || panel.id.rfind("correlation.compare.", 0) == 0 ||
      page.role == "balancing.baryon_meson.activity";
  if (!ratio || panel.logY) return 505;
  // Choose ROOT's least dense rounded scale with approximately five anchors.
  // Keep the scientific range intact; the choice changes tick density only.
  int best = 5, bestScore = std::numeric_limits<int>::max();
  for (int primary = 5; primary <= 10; ++primary) {
    Double_t low = 0., high = 0., width = 0.;
    Int_t intervals = 0;
    THLimitsFinder::Optimize(panel.yLow, panel.yHigh, primary, low, high,
                             intervals, width);
    const int anchors = intervals + 1;
    const int score = std::abs(anchors - 5) + (anchors > 6 ? 20 : 0);
    if (score < bestScore) { best = primary; bestScore = score; }
  }
  return 500 + best;
}
YAxisLabelPolicy JoinedYAxisLabelPolicy(const Page& page,
                                        const Panel& panel, bool inset) {
  YAxisLabelPolicy policy;
  policy.suppressFirst = !inset && panel.margins[2] == 0. &&
                         !PreserveJoinedLogLabels(page, panel);
  policy.suppressLast = !inset && panel.margins[3] == 0.;
  if (page.role == "multiplicity.composite" && panel.id == "lower.ratio") {
    Double_t low = 0., high = 0., width = 0.;
    Int_t intervals = 0;
    THLimitsFinder::Optimize(panel.yLow, panel.yHigh,
                             YAxisDivisions(page, panel, inset) % 100,
                             low, high, intervals, width);
    // The canvas owns the upper boundary label, beyond this pad's clip.
    policy.suppressLast = Close(high, panel.yHigh);
  }
  const bool ratio = panel.id.rfind("lower.", 0) == 0 ||
      panel.id == "g9.ratio" || panel.id.rfind("correlation.compare.", 0) == 0 ||
      page.role == "balancing.baryon_meson.activity";
  if (!inset && !panel.logY && ratio) {
    Double_t low = 0., high = 0., width = 0.;
    Int_t intervals = 0;
    THLimitsFinder::Optimize(panel.yLow, panel.yHigh,
                             YAxisDivisions(page, panel, inset) % 100,
                             low, high, intervals, width);
    // Rounded interior anchors do not touch the adjacent panel. Keep them.
    // Suppress only a label within five percent of the joined boundary.
    const double clearance = .05 * (panel.yHigh - panel.yLow);
    policy.suppressFirst = policy.suppressFirst &&
        low - panel.yLow <= clearance;
    policy.suppressLast = policy.suppressLast &&
        panel.yHigh - high <= clearance;
  }
  // A panel touching one adjacent panel still owns an independent numerical
  // scale.  Preserve its seam label when ROOT's five-primary-division
  // optimization provides only two anchors; suppressing either would leave
  // the scale numerically ambiguous.  Middle rows touch on both sides and
  // inherit the explicitly common scale shown by the end row of their stack.
  if (!inset && !panel.logY &&
      policy.suppressFirst != policy.suppressLast) {
    Double_t optimizedLow = 0., optimizedHigh = 0., width = 0.;
    Int_t intervals = 0;
    THLimitsFinder::Optimize(panel.yLow, panel.yHigh,
                             YAxisDivisions(page, panel, inset) % 100, optimizedLow,
                             optimizedHigh, intervals, width);
    policy.optimizedAnchors = intervals + 1;
    if (policy.optimizedAnchors -
            static_cast<int>(policy.suppressFirst) -
            static_cast<int>(policy.suppressLast) < 2) {
      policy.suppressFirst = false;
      policy.suppressLast = false;
    }
  }
  return policy;
}
void VerifyYAxisLabelPolicyFixtures() {
  Page page;
  Panel panel;
  panel.logY = false;
  panel.margins = {{.20, .035, .22, 0.}};
  panel.yLow = .8417700440987118;
  panel.yHigh = 1.3866668947122398;
  auto policy = JoinedYAxisLabelPolicy(page, panel, false);
  Need(!policy.suppressLast && policy.optimizedAnchors == 2,
       "joined lower linear scale loses its second numeric anchor");
  panel.margins = {{.14, .04, 0., .10}};
  panel.yLow = .009445158099908748;
  panel.yHigh = .010449635455012034;
  policy = JoinedYAxisLabelPolicy(page, panel, false);
  Need(!policy.suppressFirst && policy.optimizedAnchors == 2,
       "joined upper narrow-linear scale loses its first numeric anchor");
  panel.yLow = -.007059155933277776;
  panel.yHigh = .09529859279942896;
  policy = JoinedYAxisLabelPolicy(page, panel, false);
  Need(!policy.suppressFirst && policy.optimizedAnchors == 2,
       "joined upper zero-bearing scale loses its first numeric anchor");
}
bool FullYAxisTickValues(const Page& page, const Panel& panel) {
  // A floating multiplier would occupy the spectrum title's frame anchor.
  return (page.role == "spectra.signed_heavy" && panel.id == "g9.absolute") ||
        (page.role == "correlations.beauty" &&
         panel.id.rfind("correlation.teaching.", 0) == 0 &&
         panel.id.size() >= 12 &&
         panel.id.compare(panel.id.size() - 12, 12, ".subtraction") == 0);
}
struct YMajorTick {
  double value;
  std::string label;
};
bool RatioYAxis(const Page& page, const Panel& panel) {
  return panel.id.rfind("lower.", 0) == 0 || panel.id == "g9.ratio" ||
      panel.id.rfind("correlation.compare.", 0) == 0 ||
      page.role == "balancing.baryon_meson.activity";
}
double YFramePixels(const Page& page, const Panel& panel) {
  return page.height * (panel.geometry[3] - panel.geometry[1]) *
         (1. - panel.margins[2] - panel.margins[3]);
}
int YTickTextPixels(const Page& page, const Panel& panel) {
  return panel.reusePanel.empty() ? BodyTextPixels(page) :
      std::max(12, static_cast<int>(std::round(
          .055 * page.height * (panel.geometry[3] - panel.geometry[1]))));
}
double YTickFraction(const Panel& panel, double value) {
  return panel.logY ? std::log(value / panel.yLow) /
          std::log(panel.yHigh / panel.yLow) :
          (value - panel.yLow) / (panel.yHigh - panel.yLow);
}
double YTickBottomClearance(const Panel& panel, double separation) {
  return panel.margins[2] == 0. ? separation / 2. : 0.;
}
double YTickTopClearance(const Panel& panel, double separation) {
  return panel.margins[3] == 0. ? separation / 2. : 0.;
}
std::string YTickLabel(double value, double step, bool decade,
                       bool scientific) {
  if (std::abs(value) < std::abs(step) * 1.e-8) return "0";
  const double magnitude = std::abs(value);
  if (decade) {
    const int exponent = static_cast<int>(std::round(std::log10(magnitude)));
    return exponent == 0 ? "1" : exponent == 1 ? "10" :
           "10^{" + std::to_string(exponent) + "}";
  }
  if (scientific) {
    const int exponent = static_cast<int>(std::floor(std::log10(magnitude)));
    const double mantissa = value / std::pow(10., exponent);
    std::ostringstream out;
    out << std::setprecision(3) << mantissa << "#times10^{" << exponent << "}";
    return out.str();
  }
  int decimals = 0;
  while (decimals < 8 &&
         (std::abs(step * std::pow(10., decimals) -
                   std::round(step * std::pow(10., decimals))) > 1.e-8 ||
          std::abs(value * std::pow(10., decimals) -
                   std::round(value * std::pow(10., decimals))) > 1.e-8))
    ++decimals;
  std::ostringstream out;
  out << std::fixed << std::setprecision(decimals) << value;
  return out.str();
}
std::vector<double> LinearYTickValues(const Page& page, const Panel& panel,
                                      int limit, double minimumSeparation) {
  const double span = panel.yHigh - panel.yLow;
  const int order = static_cast<int>(std::floor(std::log10(span)));
  std::vector<double> best;
  double bestStep = 0.;
  double bestScore = std::numeric_limits<double>::infinity();
  const int clippedEdges = static_cast<int>(panel.margins[2] == 0.) +
      static_cast<int>(panel.margins[3] == 0.);
  // Select the scale before removing labels at joined panel boundaries.
  // Otherwise identical ranges can receive different steps solely because
  // one panel touches one boundary and another touches two. Seven anchors are
  // the largest useful linear scale at publication size; denser choices make
  // adjacent decimals look like separate, competing scales.
  const int candidateLimit = std::min(7, limit + clippedEdges);
  const int target = std::min(candidateLimit, panel.logY ? 4 : 5);
  struct ScaleCandidate {
    double step;
    std::vector<double> values;
  };
  std::vector<ScaleCandidate> scales;
  for (int exponent = order - 3; exponent <= order + 1; ++exponent) {
    for (double mantissa : {1., 2., 2.5, 5.}) {
      const double step = mantissa * std::pow(10., exponent);
      if (!(step > 0.) || span / step > 200.) continue;
      std::vector<double> candidates;
      const long long first = static_cast<long long>(
          std::ceil(panel.yLow / step - 1.e-10));
      const long long last = static_cast<long long>(
          std::floor(panel.yHigh / step + 1.e-10));
      for (long long index = first; index <= last; ++index) {
        const double value = index * step;
        candidates.push_back(value);
      }
      if (candidates.size() < 2 || candidates.size() > 24) continue;
      scales.push_back({step, candidates});
      if (static_cast<int>(candidates.size()) > candidateLimit) continue;
      // Prefer about five rounded anchors. Penalize sparse three-label scales
      // when a legible finer scale is available.
      const double score =
          std::abs(static_cast<int>(candidates.size()) - target) +
          (candidates.size() < 4 ? 2. : 0.) +
          (panel.logY && mantissa == 2.5 ? 1.5 : 0.);
      if (score < bestScore ||
          (score == bestScore && step > bestStep)) {
        best = std::move(candidates); bestStep = step; bestScore = score;
      }
    }
  }
  const auto visibleValues = [&](const std::vector<double>& values) {
    std::vector<double> visible;
    for (double value : values) {
      const double fraction = YTickFraction(panel, value);
      if (fraction < YTickBottomClearance(panel, minimumSeparation) ||
          fraction > 1. - YTickTopClearance(panel, minimumSeparation)) continue;
      if (!visible.empty() && fraction -
              YTickFraction(panel, visible.back()) < minimumSeparation)
        continue;
      visible.push_back(value);
    }
    return visible;
  };
  std::vector<double> visible = visibleValues(best);
  const std::size_t preferredCount = limit >= 3 ? 3 : 2;
  if (visible.size() < preferredCount && bestStep > 0.) {
    std::vector<double> fallback;
    double fallbackScore = std::numeric_limits<double>::infinity();
    double fallbackStep = 0.;
    for (const auto& scaleCandidate : scales) {
      auto candidate = visibleValues(scaleCandidate.values);
      if (candidate.size() < preferredCount) continue;
      // Stay as close as possible to the common pre-clipping scale. This
      // normally selects its first clean subdivision and avoids arbitrary
      // dense decimals merely to increase the label count.
      const double score =
          std::abs(std::log(scaleCandidate.step / bestStep)) +
          .01 * std::abs(static_cast<int>(candidate.size()) - target);
      if (score < fallbackScore ||
          (Close(score, fallbackScore) &&
           (fallback.empty() || scaleCandidate.step > fallbackStep))) {
        fallback = std::move(candidate);
        fallbackScore = score;
        fallbackStep = scaleCandidate.step;
      }
    }
    if (!fallback.empty()) visible = std::move(fallback);
  }
  Need(visible.size() >= 2,
       "y-axis has fewer than two legible numeric anchors");
  (void)page;
  return visible;
}
std::vector<YMajorTick> PanelYMajorTicks(const Page& page,
                                        const Panel& panel) {
  Need(panel.yHigh > panel.yLow && (!panel.logY || panel.yLow > 0.),
       "invalid scientific y-axis range");
  const double height = YFramePixels(page, panel);
  const int pixels = YTickTextPixels(page, panel);
  const int limit = std::clamp(static_cast<int>(height / (1.65 * pixels)), 2, 12);
  const double separation = (limit == 2 ? 1.25 : 1.55) * pixels / height;
  const double scale = std::max(std::abs(panel.yLow), std::abs(panel.yHigh));
  const bool scientific = scale < 1.e-3 || scale >= 1.e4;
  std::vector<YMajorTick> result;
  if (panel.logY && panel.yHigh / panel.yLow >= 10.) {
    std::vector<double> decades;
    for (int exponent = static_cast<int>(std::ceil(std::log10(panel.yLow)));
         exponent <= static_cast<int>(std::floor(std::log10(panel.yHigh)));
         ++exponent) {
      const double value = std::pow(10., exponent);
      const double fraction = YTickFraction(panel, value);
      if (fraction >= YTickBottomClearance(panel, separation) &&
          fraction <= 1. - YTickTopClearance(panel, separation))
        decades.push_back(value);
    }
    if (decades.size() >= 3) {
      const int stride = static_cast<int>(
          std::ceil(static_cast<double>(decades.size()) / limit));
      for (std::size_t i = 0; i < decades.size(); i += stride)
        result.push_back({decades[i], YTickLabel(decades[i], decades[i],
                                                 true, scientific)});
    }
  }
  if (result.empty() && panel.logY) {
    std::vector<double> values;
    for (int exponent = static_cast<int>(std::floor(std::log10(panel.yLow))) - 1;
         exponent <= static_cast<int>(std::ceil(std::log10(panel.yHigh))) + 1;
         ++exponent)
      for (double coefficient : {1., 2., 5.}) {
        const double value = coefficient * std::pow(10., exponent);
        const double fraction = YTickFraction(panel, value);
        if (fraction >= YTickBottomClearance(panel, separation) &&
            fraction <= 1. - YTickTopClearance(panel, separation))
          values.push_back(value);
      }
    if (values.size() >= 3) {
      const int stride = static_cast<int>(
          std::ceil(static_cast<double>(values.size()) / limit));
      for (std::size_t i = 0; i < values.size(); i += stride) {
        if (!result.empty() &&
            YTickFraction(panel, values[i]) -
                YTickFraction(panel, result.back().value) < separation)
          continue;
        result.push_back({values[i], YTickLabel(values[i], values[i],
                                                false, scientific)});
      }
      if (result.size() < 2) result.clear();
    }
  }
  if (result.empty()) {
    const auto values = LinearYTickValues(page, panel, limit, separation);
    const double step = values[1] - values[0];
    for (double value : values)
      result.push_back({value, YTickLabel(value, step, false, scientific)});
  }
  const double referenceFraction = panel.logY && panel.yLow <= 1. &&
      panel.yHigh >= 1. ? YTickFraction(panel, 1.) : -1.;
  const bool referenceDrawable = referenceFraction >=
      YTickBottomClearance(panel, separation) && referenceFraction <=
      1. - YTickTopClearance(panel, separation);
  // The unit reference is the scientifically essential anchor on every
  // tune/reference ratio. Preserve it when it fits inside the frame, even
  // when thinning a logarithmic scale. A joined boundary still owns clipping.
  if (panel.logY && RatioYAxis(page, panel) && panel.yLow <= 1. &&
      panel.yHigh >= 1. && referenceDrawable &&
      std::none_of(result.begin(), result.end(), [](const YMajorTick& tick) {
        return Close(tick.value, 1.);
      })) {
    result.erase(std::remove_if(result.begin(), result.end(),
        [&](const YMajorTick& tick) {
          return std::abs(YTickFraction(panel, tick.value) -
                          referenceFraction) < separation;
        }), result.end());
    result.push_back({1., "1"});
    std::sort(result.begin(), result.end(),
              [](const YMajorTick& a, const YMajorTick& b) {
                return a.value < b.value;
              });
  }
  // If protecting the unit reference displaced both adjacent 1-2-5 ticks,
  // rebuild a three-anchor canonical scale around it. This keeps every visible
  // scale independently readable without crowding the reference label.
  const double finalSeparation =
      (limit == 2 ? 1.2 : 1.4) * pixels / height;
  if (limit >= 3 && panel.logY && RatioYAxis(page, panel) &&
      result.size() < 3 &&
      panel.yLow <= 1. && panel.yHigh >= 1. && referenceDrawable) {
    const auto bestReferenceScale = [&](const std::vector<double>& coefficients) {
      std::vector<double> candidates;
      for (int exponent =
               static_cast<int>(std::floor(std::log10(panel.yLow))) - 1;
           exponent <= static_cast<int>(std::ceil(std::log10(panel.yHigh))) + 1;
           ++exponent) {
        for (double coefficient : coefficients) {
          const double value = coefficient * std::pow(10., exponent);
          const double fraction = YTickFraction(panel, value);
          if (value < panel.yLow || value > panel.yHigh ||
              fraction < YTickBottomClearance(panel, finalSeparation) ||
              fraction > 1. - YTickTopClearance(panel, finalSeparation))
            continue;
          candidates.push_back(value);
        }
      }
      std::sort(candidates.begin(), candidates.end());
      candidates.erase(std::unique(candidates.begin(), candidates.end(),
          [](double a, double b) { return Close(a, b); }), candidates.end());
      std::vector<double> selected;
      double selectedScore = -1.;
      for (std::size_t i = 0; i < candidates.size(); ++i)
        for (std::size_t j = i + 1; j < candidates.size(); ++j)
          for (std::size_t k = j + 1; k < candidates.size(); ++k) {
            const std::vector<double> values = {
                candidates[i], candidates[j], candidates[k]};
            if (std::none_of(values.begin(), values.end(),
                             [](double value) { return Close(value, 1.); }))
              continue;
            const double firstGap = YTickFraction(panel, values[1]) -
                YTickFraction(panel, values[0]);
            const double secondGap = YTickFraction(panel, values[2]) -
                YTickFraction(panel, values[1]);
            if (firstGap + 1.e-12 < finalSeparation ||
                secondGap + 1.e-12 < finalSeparation)
              continue;
            const int nonPreferred = static_cast<int>(std::count_if(
                values.begin(), values.end(), [](double value) {
                  const double coefficient = value / std::pow(
                      10., std::floor(std::log10(value)));
                  return Close(coefficient, 7.5);
                }));
            const double score =
                YTickFraction(panel, values[2]) -
                YTickFraction(panel, values[0]) +
                .1 * std::min(firstGap, secondGap) - .1 * nonPreferred;
            if (score > selectedScore) {
              selected = values;
              selectedScore = score;
            }
          }
      return selected;
    };
    auto best = bestReferenceScale({1., 2., 5.});
    if (best.empty())
      best = bestReferenceScale({1., 2., 3., 4., 5., 7.5});
    if (!best.empty()) {
      result.clear();
      for (double value : best)
        result.push_back({value,
            YTickLabel(value, value, false, scientific)});
    }
  }
  // Extremely short or tightly constrained panels may have room for only two
  // independently legible anchors. Full publication packages apply a stricter
  // three-label acceptance check after rendering, where the complete layout is
  // available for review.
  Need(result.size() >= 2,
       "y-axis has fewer than two legible numeric labels");
  for (std::size_t i = 1; i < result.size(); ++i)
    Need((YTickFraction(panel, result[i].value) -
          YTickFraction(panel, result[i-1].value)) * height >=
             (limit == 2 ? 1.2 : 1.4) * pixels,
         "adjacent y-axis labels are too close at publication size");
  return result;
}
bool SameYAxisScale(const Panel& left, const Panel& right) {
  return left.logY == right.logY &&
      left.reusePanel.empty() == right.reusePanel.empty() &&
      SameBinary64(left.yLow, right.yLow) &&
      SameBinary64(left.yHigh, right.yHigh);
}
std::vector<YMajorTick> YMajorTicks(const Page& page, const Panel& panel) {
  auto result = PanelYMajorTicks(page, panel);
  if (!panel.reusePanel.empty() || SharedRightAxis(panel)) return result;
  std::vector<const Panel*> peers;
  for (const auto& candidate : page.panels)
    if (!SharedRightAxis(candidate) && SameYAxisScale(panel, candidate))
      peers.push_back(&candidate);
  if (peers.size() < 2) return result;

  std::vector<std::vector<YMajorTick>> peerTicks;
  peerTicks.reserve(peers.size());
  double minimumHeight = std::numeric_limits<double>::infinity();
  int maximumPixels = 0;
  for (const Panel* peer : peers) {
    peerTicks.push_back(PanelYMajorTicks(page, *peer));
    minimumHeight = std::min(minimumHeight, YFramePixels(page, *peer));
    maximumPixels = std::max(maximumPixels, YTickTextPixels(page, *peer));
  }
  std::vector<YMajorTick> united;
  for (const auto& ticks : peerTicks) {
    for (const auto& tick : ticks) {
      const auto found = std::find_if(united.begin(), united.end(),
          [&](const YMajorTick& item) { return Close(item.value, tick.value); });
      if (found == united.end()) united.push_back(tick);
      else Need(found->label == tick.label,
                "same-scale y-axis tick formatting differs");
    }
  }
  // Same-range joined rows share one printed scale.  Recover a rounded edge
  // anchor omitted solely by centred-text clipping when the glyph can instead
  // be anchored inward without touching the seam.
  if (!panel.logY && united.size() >= 2) {
    double step = std::numeric_limits<double>::infinity();
    std::sort(united.begin(), united.end(),
              [](const YMajorTick& a, const YMajorTick& b) {
                return a.value < b.value;
              });
    for (std::size_t index = 1; index < united.size(); ++index)
      step = std::min(step, united[index].value - united[index - 1].value);
    const double scale = std::max(std::abs(panel.yLow), std::abs(panel.yHigh));
    const bool scientific = scale < 1.e-3 || scale >= 1.e4;
    if (std::isfinite(step) && step > 0.) {
      const long long first = static_cast<long long>(
          std::ceil(panel.yLow / step - 1.e-10));
      const long long last = static_cast<long long>(
          std::floor(panel.yHigh / step + 1.e-10));
      for (long long index = first; index <= last; ++index) {
        const double value = index * step;
        if (std::any_of(united.begin(), united.end(),
              [&](const YMajorTick& item) { return Close(item.value, value); }))
          continue;
        double minimumEdgePixels = std::numeric_limits<double>::infinity();
        for (const Panel* peer : peers) {
          const double fraction = YTickFraction(*peer, value);
          minimumEdgePixels = std::min(minimumEdgePixels,
              std::min(fraction, 1. - fraction) * YFramePixels(page, *peer));
        }
        if (minimumEdgePixels >= .35 * maximumPixels)
          united.push_back({value,
              YTickLabel(value, step, false, scientific)});
      }
    }
  }
  std::sort(united.begin(), united.end(),
            [](const YMajorTick& a, const YMajorTick& b) {
              return a.value < b.value;
            });
  const auto legible = [&](const std::vector<YMajorTick>& ticks) {
    for (std::size_t index = 1; index < ticks.size(); ++index)
      if ((YTickFraction(panel, ticks[index].value) -
           YTickFraction(panel, ticks[index - 1].value)) * minimumHeight <
          1.2 * maximumPixels)
        return false;
    return ticks.size() >= 2;
  };
  if (legible(united)) return united;

  std::vector<YMajorTick> common;
  for (const auto& tick : peerTicks.front()) {
    bool present = true;
    for (std::size_t peer = 1; peer < peerTicks.size(); ++peer)
      present = present && std::any_of(peerTicks[peer].begin(),
          peerTicks[peer].end(), [&](const YMajorTick& item) {
            return Close(item.value, tick.value) && item.label == tick.label;
          });
    if (present) common.push_back(tick);
  }
  Need(legible(common),
       "same-scale y axes have no common legible label set");
  return common;
}
double YTickLabelX(const Page& page, const Panel& panel) {
  const double padWidth = page.width *
      (panel.geometry[2] - panel.geometry[0]);
  return panel.margins[0] - std::max(.008, .3 * YTickTextPixels(page, panel) /
                                            padWidth);
}
double YTickLabelY(const Panel& panel, double value) {
  return panel.margins[2] +
      (1. - panel.margins[2] - panel.margins[3]) * YTickFraction(panel, value);
}
int YTickTextAlign(const Page& page, const Panel& panel, double value) {
  const double distance = .75 * YTickTextPixels(page, panel);
  const double fromBottom = YTickFraction(panel, value) *
      YFramePixels(page, panel);
  const double fromTop = (1. - YTickFraction(panel, value)) *
      YFramePixels(page, panel);
  if (fromBottom < distance) return 31;
  if (fromTop < distance) return 33;
  return 32;
}
bool AxisLabelSuppressed(const TAxis& axis, int labelNumber) {
  const TList* modified = axis.GetModifiedLabels();
  if (modified == nullptr) return false;
  TIter iterator(modified);
  while (const auto* object = iterator()) {
    const auto* label = dynamic_cast<const TAxisModLab*>(object);
    if (label != nullptr && label->GetLabNum() == labelNumber &&
        label->GetSize() == 0.)
      return true;
  }
  return false;
}
double CategoryTickInnerY(const Page& page, const Panel& panel, bool top) {
  // Keep species separators visible on short ratio panels at print size.
  const double frameHeight = (panel.geometry[3]-panel.geometry[1])*page.height*
      (1-panel.margins[2]-panel.margins[3]);
  const double fraction = SpeciesCategoryAxis(page)
      ? .23*BodyTextPixels(page)/frameHeight : .012;
  if (panel.logY) {
    const double factor = std::pow(panel.yHigh / panel.yLow, fraction);
    return top ? panel.yHigh / factor : panel.yLow * factor;
  }
  const double delta = (panel.yHigh - panel.yLow) * fraction;
  return top ? panel.yHigh - delta : panel.yLow + delta;
}
double YTitleX(const Page& page, const Panel& panel) {
  const double width=page.width*(panel.geometry[2]-panel.geometry[0]);
  const auto yTicks = YMajorTicks(page, panel);
  const bool longCorrelationScale =
      page.role.find("correlations.") == 0 &&
      panel.yTitle.find("#frac") != std::string::npos &&
      std::any_of(yTicks.begin(), yTicks.end(), [](const YMajorTick& tick) {
                    return tick.label.find("^{") == std::string::npos &&
                           tick.label.size() >= 7;
                  });
  // A stacked fraction is substantially deeper than ordinary rotated text.
  // Move it one text height farther from long fixed-decimal labels; shorter
  // correlation scales retain the established title position.
  const double base=page.role.find("correlations.")==0 ?
      (longCorrelationScale ? .005 : .025) :
      (page.role=="balancing.baryon_meson.all_triggers" ? .060 :
       (page.role.find("balancing.")==0 && panel.id.rfind("upper.",0)==0 ? .05 : .075));
  // Keep the rotated fraction inside the page even on long decimal scales.
  const double minimum = (longCorrelationScale ? .006 : .012) *
      SingleSpeciesWidthScale(page);
  return std::max(minimum,
                  base*SingleSpeciesWidthScale(page)-.3*BodyTextPixels(page)/width);
}
bool ShowOperationalNotes(const Page& page) {
  return !page.scientificHeader.empty();
}
bool DrawnPanelNote(const Page& page, const Panel& panel) {
  return ShowOperationalNotes(page) && !panel.note.empty() &&
      !(page.role=="multiplicity.composite" &&
        (panel.id=="upper.distribution" || panel.id=="lower.ratio")) &&
      page.role.rfind("balancing.",0)!=0 &&
      page.role.rfind("correlations.",0)!=0;
}
double PanelXTitleY(const Page& page, const Panel& panel) {
  if (page.role == "multiplicity.composite") {
    if (panel.id == "upper.distribution" && panel.margins[2] > 0.)
      return .065;
    return .23;
  }
  return page.role == "spectra.signed_heavy" ? .18 : .09;
}

std::vector<ExpectedText> ExpectedPanelTexts(const Page& page,
                                             const Panel& panel,
                                             const std::vector<Page>& pages,
                                             std::size_t panelIndex) {
  std::vector<ExpectedText> result;
  const bool inset = !panel.reusePanel.empty();
  VerifyPanelLabelContentClearance(page,panel,pages,panelIndex);
  const int textPixels = BodyTextPixels(page);
  const auto xFraction = [&](double value) {
    return panel.logX ? std::log(value / panel.xLow) /
                            std::log(panel.xHigh / panel.xLow)
                      : (value - panel.xLow) / (panel.xHigh - panel.xLow);
  };
  if (!inset && !panel.yTitle.empty() && !SharedStackYTitle(page, panel)) {
    result.push_back(TextExpectation(
        panel.yTitle, YTitleX(page, panel),
        (panel.margins[2] + 1 - panel.margins[3]) / 2,
        textPixels, 1, 23, 90));
  }
  if (!SharedRightAxis(panel))
    for (const auto& tick : YMajorTicks(page, panel))
      result.push_back(TextExpectation(tick.label,
          YTickLabelX(page, panel), YTickLabelY(panel, tick.value),
          YTickTextPixels(page, panel), 1,
          YTickTextAlign(page, panel, tick.value)));
  const double frameWidth = 1 - panel.margins[0] - panel.margins[1];
  for (const auto& tick : panel.ticks) {
    const bool rotate = RotateCategoryLabels(page, panel);
    result.push_back(TextExpectation(
        tick.second, panel.margins[0] + frameWidth * xFraction(tick.first) +
            JoinedEndLabelOffset(page, panel, tick.first),
        CategoryLabelY(page, panel), inset ? 14 : CategoryTextPixels(page), 1,
        SpeciesCategoryAxis(page) ? 21 : rotate ? 32 : 23, rotate ? 90 : 0));
  }
  for (double coordinate : StatusRailCoordinates(page, panel, pages)) {
    result.push_back(TextExpectation(
        "#times", panel.margins[0] + frameWidth * xFraction(coordinate),
        StatusRailY(page, panel), inset ? 11 : textPixels - 2,
        kGray + 2, 22));
  }
  if (page.role == "multiplicity.composite" &&
      panel.id == "upper.distribution" && panel.annotations.empty()) {
    const auto lines = P1InformationLines(page);
    for (std::size_t i = 0; i < lines.size(); ++i)
      result.push_back(TextExpectation(lines[i], P1InformationX,
                                       kP1InformationY.at(i),
                                       kP1InformationPixels.at(i)));
  }
  if (!inset && !panel.xTitle.empty() && !SharedXTitle(page) &&
      !(CategoricalAxis(page,panel) && panel.id.rfind("lower.",0)==0)) {
    const bool p1 = page.role == "multiplicity.composite";
    result.push_back(TextExpectation(
        panel.xTitle, p1 ? 1-panel.margins[1] :
            (panel.margins[0] + 1 - panel.margins[1]) / 2,
        PanelXTitleY(page, panel), textPixels, 1, p1 ? 33 : 23));
  }
  const bool drawn = PanelHasDrawing(page, panel, pages, panelIndex);
  if (!drawn) {
    result.push_back(TextExpectation(
        panel.status == "NOT_MATERIALIZED"
            ? "NOT_MATERIALIZED"
            : panel.status == "PRESENT_UNDEFINED"
                  ? "PRESENT / UNDEFINED"
            : panel.status == "PRESENT_NO_DRAWABLE_CENTER"
                  ? "PRESENT / NO REGULAR DRAW"
            : panel.logY && panel.status == "AVAILABLE"
                  ? "No positive values on logarithmic axis"
                  : "Unavailable projection",
        .5, BlankStatusY(page,panel), textPixels, 1, 22));
    if (!panel.note.empty()) {
      const auto lines=StatusNoteLines(panel.note);
      for (std::size_t i=0;i<lines.size();++i)
        result.push_back(TextExpectation(lines[i], .5,
                                         BlankNoteY(page,panel)-BlankNoteStep(page,panel)*i,
                                         std::max(12, textPixels - 3),
                                         kGray + 2, 22));
    }
  }
  for (const auto& item : panel.annotations)
    result.push_back(TextExpectation(item.text,item.x,item.y,item.size));
  const auto classTexts = InsetClassTexts(page, panel);
  result.insert(result.end(), classTexts.begin(), classTexts.end());
  const auto stateGlyphs = StateGlyphTexts(page, panel, pages);
  result.insert(result.end(), stateGlyphs.begin(), stateGlyphs.end());
  if (drawn && DrawnPanelNote(page, panel)) {
    const bool upperNote = panel.id.rfind("upper.",0)==0 ||
                           panel.id == "g9.absolute";
    const double noteY = upperNote ? .89 : .025;
    result.push_back(TextExpectation(
        panel.note, panel.margins[0], noteY,
        inset ? 11 : textPixels - 3));
  }
  if (!inset) result.push_back(PanelLabelText(page, panelIndex));
  return result;
}
void VerifyTexts(const TList& primitives,
                 const std::vector<ExpectedText>& expected) {
  std::vector<const TLatex*> actual;
  TIter iterator(&primitives);
  while (const auto* primitive = iterator()) {
    if (const auto* text = dynamic_cast<const TLatex*>(primitive))
      actual.push_back(text);
  }
  Need(actual.size() == expected.size(),
       "visible scientific text object set differs from drawing record");
  for (std::size_t index = 0; index < expected.size(); ++index) {
    const TLatex& text = *actual[index];
    const ExpectedText& item = expected[index];
    Need(std::string(text.GetTitle()) == item.text &&
         text.TestBit(TLatex::kTextNDC) &&
         StoredFloatClose(text.GetX(), item.x) &&
         StoredFloatClose(text.GetY(), item.y) &&
         text.GetTextFont() == 43 &&
         StoredFloatClose(text.GetTextSize(), item.size) &&
         text.GetTextColor() == item.color &&
         text.GetTextAlign() == item.align &&
         StoredFloatClose(text.GetTextAngle(), item.angle),
         "visible scientific text differs from drawing record");
  }
}
struct ExpectedLegendEntry {
  std::string label, option;
  const Series* series;
  double markerSize;
  int lineStyle;
  bool neutralColor = false;
};
struct ExpectedLegend {
  std::array<double, 4> geometry;
  int columns;
  double textSize;
  bool checkMargin;
  double margin;
  std::vector<ExpectedLegendEntry> entries;
};
std::vector<std::pair<std::string, const Series*>> PageTuneSamples(const Page& page) {
  std::vector<std::pair<std::string, const Series*>> result;
  std::set<std::string> seen;
  for (const auto& panel : page.panels) for (const auto& series : panel.series)
    if (seen.insert(series.tune).second) result.emplace_back(series.tune, &series);
  SortTuneSamples(result);
  return result;
}
const Panel* TuneLegendPanel(const Page& page) {
  // Pair-sign correlation pages identify their tune in the panel headings.
  for (const auto& panel : page.panels)
    if (panel.id.rfind("correlation.balance.", 0) == 0 ||
        panel.id.rfind("correlation.teaching.", 0) == 0) return nullptr;
  const Panel* target = nullptr;
  for (const auto& panel : page.panels) {
    if (!panel.reusePanel.empty() || panel.series.empty() ||
        panel.id.rfind("lower.", 0) == 0 || panel.id == "g9.ratio") continue;
    if (target == nullptr || panel.geometry[3] > target->geometry[3] ||
        (panel.geometry[3] == target->geometry[3] &&
         panel.geometry[0] > target->geometry[0])) target = &panel;
  }
  return target;
}
int TuneLegendTextPixels(const Page& page) {
  return BodyTextPixels(page) + (page.width > 1500 ? 2 : 0);
}
std::array<double, 4> InsideTuneLegendBox(const Page& page, const Panel& panel,
                                        std::size_t count) {
  // Keep the reference multiplicity key exactly where it was specified.
  if (page.role == "multiplicity.composite" ||
      page.role == "balancing.baryon_meson.activity")
    return LegendBoxClearingPanelLabel(
        page, panel, PanelIndex(page, panel), panel.legend);
  if (panel.margins[3] > .25) {
    const double pw=page.width*(panel.geometry[2]-panel.geometry[0]);
    const double ph=page.height*(panel.geometry[3]-panel.geometry[1]);
    const double font=TuneLegendTextPixels(page);
    const double right=1-panel.margins[1]-.025;
    const double width=font*(.62*12+3.)/pw;
    const double height=1.65*font*count/ph;
    const double top=.97;
    const std::array<double,4> box{{right-width,top-height,right,top}};
    return LegendBoxClearingPanelLabel(
        page, panel, PanelIndex(page, panel), box);
  }
  const double pixelWidth = page.width * (panel.geometry[2]-panel.geometry[0]);
  const double pixelHeight = page.height * (panel.geometry[3]-panel.geometry[1]);
  const double font = TuneLegendTextPixels(page);
  const bool correlation = page.role.rfind("correlations.",0)==0;
  const double gapX = (correlation ? 1.5 : .65)*font/pixelWidth;
  const double gapY = (correlation ? 1.25 : .65)*font/pixelHeight;
  const double left = panel.margins[0]+gapX, right = 1-panel.margins[1]-gapX;
  const double bottom = panel.margins[2]+gapY, top = 1-panel.margins[3]-gapY;
  std::size_t longest = 0;
  for (const auto& tune : PageTuneSamples(page)) longest = std::max(longest, tune.first.size());
  const double width = font*(.62*longest+3.)/pixelWidth;
  const double height = 1.65*font*count/pixelHeight;
  Need(width <= right-left && height <= top-bottom,
       "tune legend cannot fit inside scientific frame");
  const auto xNdc = [&](double value) {
    const double fraction = panel.logX ? std::log(std::max(value,panel.xLow)/panel.xLow)/
        std::log(panel.xHigh/panel.xLow) : (value-panel.xLow)/(panel.xHigh-panel.xLow);
    return panel.margins[0]+fraction*(1-panel.margins[0]-panel.margins[1]);
  };
  const auto yNdc = [&](double value) {
    const double fraction = panel.logY ? std::log(std::max(value,panel.yLow)/panel.yLow)/
        std::log(panel.yHigh/panel.yLow) : (value-panel.yLow)/(panel.yHigh-panel.yLow);
    return panel.margins[2]+fraction*(1-panel.margins[2]-panel.margins[3]);
  };
  std::vector<std::array<double, 4>> occupied;
  occupied.push_back(PanelLabelReservedBox(page, PanelIndex(page, panel)));
  // Use the same text envelopes as final content verification.  A fixed
  // .56-pad width falsely blocks the tune key when a short caption moves
  // beside the panel letter.
  const auto annotations = PanelAnnotationBoxes(page, panel);
  occupied.insert(occupied.end(), annotations.begin(), annotations.end());
  for (const auto& series : panel.series) for (const auto& point : series.points) {
    if (!Drawable(panel, point)) continue;
    double x1 = point.x, x2 = point.x;
    if (series.mode == "categories") {
      const bool savedEdges=page.role=="balancing.baryon_meson.all_triggers" &&
          std::isfinite(point.binLow) &&
          std::isfinite(point.binHigh) && point.binLow < point.binHigh;
      x1=savedEdges?point.binLow:point.x-CategoryHalfWidth(page);
      x2=savedEdges?point.binHigh:point.x+CategoryHalfWidth(page);
    }
    if (series.mode == "histogram" && std::isfinite(point.binLow) && std::isfinite(point.binHigh)) {
      x1 = point.binLow; x2 = point.binHigh;
    }
    const double error = std::isfinite(point.error) ? point.error : 0.;
    occupied.push_back({xNdc(x1)-gapX/2, yNdc(point.y-error)-gapY/2,
                        xNdc(x2)+gapX/2, yNdc(point.y+error)+gapY/2});
  }
  // Search the top-right frame first. No opaque legend may hide a curve or
  // its error interval. Only display coordinates enter this layout decision.
  for (int row = 0; row <= 20; ++row) for (int column = 0; column <= 20; ++column) {
    const double x = right-width-(right-left-width)*column/20.;
    const double y = top-height-(top-bottom-height)*row/20.;
    const std::array<double,4> box{{x,y,x+width,y+height}};
    const bool clear = std::none_of(occupied.begin(), occupied.end(), [&](const auto& data) {
      return box[0] < data[2] && box[2] > data[0] && box[1] < data[3] && box[3] > data[1];
    });
    if (clear) return box;
  }
  throw std::runtime_error("no clear in-frame tune legend position for " + page.filename);
}
void VerifyLegendEntry(const TLegendEntry& actual,
                       const ExpectedLegendEntry& expected) {
  Need(std::string(actual.GetLabel()) == expected.label &&
       std::string(actual.GetOption()) == expected.option,
       "scientific legend label/option differs from drawing record");
  const auto* sample = dynamic_cast<const TGraphErrors*>(actual.GetObject());
  const bool neutralLine = expected.neutralColor;
  Need(sample != nullptr &&
       sample->GetLineColor() ==
           (neutralLine ? kBlack : Color(expected.series->color)) &&
       sample->GetMarkerColor() ==
           (neutralLine ? kBlack : Color(expected.series->color)) &&
       sample->GetMarkerStyle() == Marker(expected.series->marker) &&
       StoredFloatClose(sample->GetMarkerSize(),
                        expected.markerSize) &&
       sample->GetLineStyle() == expected.lineStyle &&
       sample->GetLineWidth() ==
           (neutralLine ? ScientificLineWidth(*expected.series) : 1),
       "scientific legend sample style differs from drawing record");
}
void VerifyLegends(const TList& primitives,
                   const std::vector<ExpectedLegend>& expected) {
  std::vector<const TLegend*> actual;
  TIter iterator(&primitives);
  while (const auto* primitive = iterator()) {
    if (const auto* legend = dynamic_cast<const TLegend*>(primitive))
      actual.push_back(legend);
  }
  Need(actual.size() == expected.size(),
       "scientific legend object set differs from drawing record");
  for (std::size_t index = 0; index < expected.size(); ++index) {
    const TLegend& legend = *actual[index];
    const ExpectedLegend& item = expected[index];
    Need(StoredFloatClose(legend.GetX1NDC(), item.geometry[0]) &&
         StoredFloatClose(legend.GetY1NDC(), item.geometry[1]) &&
         StoredFloatClose(legend.GetX2NDC(), item.geometry[2]) &&
         StoredFloatClose(legend.GetY2NDC(), item.geometry[3]) &&
         legend.GetNColumns() == item.columns &&
         legend.GetBorderSize() == 0 && legend.GetFillStyle() == 0 &&
         legend.GetTextFont() == 43 &&
         StoredFloatClose(legend.GetTextSize(), item.textSize) &&
         (!item.checkMargin || StoredFloatClose(legend.GetMargin(), item.margin)),
         "scientific legend geometry/style differs from drawing record");
    std::vector<const TLegendEntry*> entries;
    TIter entryIterator(legend.GetListOfPrimitives());
    while (const auto* primitive = entryIterator()) {
      const auto* entry = dynamic_cast<const TLegendEntry*>(primitive);
      Need(entry != nullptr, "scientific legend contains a non-entry primitive");
      entries.push_back(entry);
    }
    Need(entries.size() == item.entries.size(),
         "scientific legend entry set differs from drawing record");
    for (std::size_t entryIndex = 0; entryIndex < entries.size(); ++entryIndex)
      VerifyLegendEntry(*entries[entryIndex], item.entries[entryIndex]);
  }
}
bool InFrameClassKey(const Page& page) {
  return page.role.rfind("balancing.activity.", 0) == 0 &&
      (page.filename.find(".extremes.pdf") != std::string::npos ||
       page.filename.find(".extremes.trigger-") != std::string::npos);
}
std::map<int, const Series*> ClassSamples(const Page& page) {
  std::map<int, const Series*> result;
  for (const auto& panel : page.panels) for (const auto& series : panel.series)
    result.emplace(series.lineStyle, &series);
  return result;
}
bool ClassKeyClearsData(const Page& page, const Panel& panel,
                       const std::array<double,4>& box, double gapX, double gapY) {
  if (box[0] < panel.margins[0]+gapX ||
      box[1] < panel.margins[2]+gapY ||
      box[2] > 1-panel.margins[1]-gapX ||
      box[3] > 1-panel.margins[3]-gapY) return false;
  if (BoxesOverlap(box, PanelLabelReservedBox(page, PanelIndex(page, panel))))
    return false;
  const auto xNdc = [&](double x) {
    return panel.margins[0]+(x-panel.xLow)/(panel.xHigh-panel.xLow)*
        (1-panel.margins[0]-panel.margins[1]);
  };
  const auto yNdc = [&](double y) {
    const double f=panel.logY ? std::log(std::max(y,panel.yLow)/panel.yLow)/
        std::log(panel.yHigh/panel.yLow) : (y-panel.yLow)/(panel.yHigh-panel.yLow);
    return panel.margins[2]+f*(1-panel.margins[2]-panel.margins[3]);
  };
  for (const auto& series : panel.series) for (const auto& point : series.points) {
    if (!Drawable(panel,point)) continue;
    const double error=std::isfinite(point.error) ? point.error : 0.;
    const bool savedEdges=page.role=="balancing.baryon_meson.all_triggers" &&
        series.mode=="categories" &&
        std::isfinite(point.binLow) && std::isfinite(point.binHigh) &&
        point.binLow < point.binHigh;
    const double x1 = savedEdges ? point.binLow :
        point.x-CategoryHalfWidth(page);
    const double x2 = savedEdges ? point.binHigh :
        point.x+CategoryHalfWidth(page);
    if (box[0] < xNdc(x2)+gapX &&
        box[2] > xNdc(x1)-gapX &&
        box[1] < yNdc(point.y+error)+gapY &&
        box[3] > yNdc(point.y-error)-gapY) return false;
  }
  // Candidate panels are the right-hand tune rows, with no scientific text.
  return panel.annotations.empty();
}
std::pair<const Panel*,std::array<double,4>> ActivityClassKey(const Page& page) {
  if (!InFrameClassKey(page)) return {nullptr,{}};
  const Panel* top=TuneLegendPanel(page);
  Need(top!=nullptr,"activity class key lacks a right-hand panel");
  const auto samples=ClassSamples(page);
  Need(samples.size()==3,"selected activity key requires three saved classes");
  const double font=TuneLegendTextPixels(page);
  std::size_t longest=0;
  for (const auto& item : samples) longest=std::max(longest,item.second->label.size());
  std::vector<const Panel*> candidates;
  for (const auto& panel : page.panels)
    if (panel.id.rfind("upper.",0)==0 && panel.geometry[0]==top->geometry[0])
      candidates.push_back(&panel);
  std::sort(candidates.begin(),candidates.end(),[](const Panel* a,const Panel* b) {
    return a->geometry[3]>b->geometry[3];
  });
  // First align beside the tune key. The next science row is the fallback.
  for (const Panel* panel : candidates) {
    const double pw=page.width*(panel->geometry[2]-panel->geometry[0]);
    const double ph=page.height*(panel->geometry[3]-panel->geometry[1]);
    const double gx=.65*font/pw, gy=.65*font/ph;
    const double width=font*(.55*longest+5.5)/pw;
    const double height=1.65*font*samples.size()/ph;
    double right=1-panel->margins[1]-gx, upper=1-panel->margins[3]-gy;
    if (panel==top) {
      const auto tune=InsideTuneLegendBox(page,*panel,PageTuneSamples(page).size());
      right=tune[0]-gx;upper=tune[3];
    }
    const std::array<double,4> box{right-width,upper-height,right,upper};
    if (ClassKeyClearsData(page,*panel,box,gx,gy)) return {panel,box};
    if (panel!=top) {
      // Added species can occupy the old upper-right class-key position.
      // Search the same middle frame without crossing any error envelope.
      const double step=.5*font/ph;
      for (double y=upper-step; y-height>=panel->margins[2]+gy; y-=step) {
        const std::array<double,4> lowerBox{right-width,y-height,right,y};
        if (ClassKeyClearsData(page,*panel,lowerBox,gx,gy))
          return {panel,lowerBox};
      }
      break;
    }
  }
  throw std::runtime_error("no clear top or middle activity-class legend for "+page.filename);
}
std::array<double,4> LegendBoxClearingPanelContent(
    const Page& page, const Panel& panel, const std::vector<Page>& pages,
    std::size_t panelIndex, const std::array<double,4>& original) {
  std::vector<std::array<double,4>> occupied{
      PanelLabelReservedBox(page,panelIndex)};
  const auto annotations=PanelAnnotationBoxes(page,panel);
  occupied.insert(occupied.end(),annotations.begin(),annotations.end());
  const auto data=PanelDataBoxes(page,panel,panelIndex);
  occupied.insert(occupied.end(),data.begin(),data.end());
  for (const auto& glyph : StateGlyphTexts(page,panel,pages))
    occupied.push_back(TextInkBox(page,panel,glyph));
  const auto clear=[&](const std::array<double,4>& box) {
    return std::none_of(occupied.begin(),occupied.end(),[&](const auto& item) {
      return BoxesOverlap(box,item);
    });
  };
  if (clear(original)) return original;
  const double width=original[2]-original[0], height=original[3]-original[1];
  const double pixelWidth=page.width*(panel.geometry[2]-panel.geometry[0]);
  const double pixelHeight=page.height*(panel.geometry[3]-panel.geometry[1]);
  const double gapX=.65*PanelLegendTextPixels(page)/pixelWidth;
  const double gapY=.65*PanelLegendTextPixels(page)/pixelHeight;
  const double left=panel.margins[0]+gapX;
  const double right=1-panel.margins[1]-gapX;
  const double bottom=panel.margins[2]+gapY;
  const double top=1-panel.margins[3]-gapY;
  Need(width<=right-left && height<=top-bottom,
       "scientific legend cannot fit inside panel frame");
  for (int row=0;row<=32;++row) for (int column=0;column<=32;++column) {
    const double x=right-width-(right-left-width)*column/32.;
    const double y=top-height-(top-bottom-height)*row/32.;
    const std::array<double,4> box{{x,y,x+width,y+height}};
    if (clear(box)) return box;
  }
  throw std::runtime_error("no content-clear scientific legend position for "+
                           page.filename+" "+panel.id);
}
std::vector<ExpectedLegend> ExpectedPanelLegends(
    const Page& page, const Panel& panel, const std::vector<Page>& pages,
    std::size_t panelIndex) {
  if (!panel.reusePanel.empty()) return {};
  std::vector<ExpectedLegend> result;
  ExpectedLegend legend{PanelScientificLegendBox(page, panel, panelIndex), 1,
                        double(PanelLegendTextPixels(page)), true,
                        .12, {}};
  const bool sideLegend = panel.margins[1] > .3;
  if (!sideLegend) {
    legend.columns = panel.id.rfind("correlation.balance.", 0) == 0 ? 2 :
        page.role.find("kinematics.") == 0 ? 3 :
        page.role == "balancing.baryon_meson.activity" ? 2 : 1;
  }
  std::set<std::string> labels;
  const auto selected = SelectedSeries(page, panel, pages);
  for (std::size_t seriesIndex = 0; seriesIndex < selected.size(); ++seriesIndex) {
    const Series* series = selected[seriesIndex];
    if (!ExpectedGraphs(page, panel, *series, panelIndex, seriesIndex).empty() &&
        !series->legendLabel.empty() && series->legendLabel != series->tune &&
        series->legendLabel != TuneDisplayName(series->tune) &&
        labels.insert(series->legendLabel).second) {
      legend.entries.push_back({series->legendLabel, "lp", series, 1.4,
                                series->lineStyle});
    }
  }
  if (!legend.entries.empty()) result.push_back(std::move(legend));
  if (TuneLegendPanel(page) == &panel) {
    const auto tunes = PageTuneSamples(page);
    if (!tunes.empty()) {
      ExpectedLegend key{InsideTuneLegendBox(page, panel, tunes.size()), 1,
                         double(TuneLegendTextPixels(page)), true, .12, {}};
      for (const auto& tune : tunes)
        key.entries.push_back({TuneDisplayName(tune.first), tune.second->marker == "none" ? "l" : "lp",
                               tune.second, tune.second->marker == "none" ? 0. : 1.4, 1});
      result.push_back(std::move(key));
    }
  }
  const auto classKey=ActivityClassKey(page);
  if (classKey.first==&panel) {
    ExpectedLegend key{classKey.second,1,double(TuneLegendTextPixels(page)),true,.56,{}};
    for (const auto& item : ClassSamples(page))
      key.entries.push_back({item.second->label,"l",item.second,0.,
                              item.first,true});
    result.push_back(std::move(key));
  }
  const auto label=PanelLabelReservedBox(page,panelIndex);
  const auto annotations=PanelAnnotationBoxes(page,panel);
  const auto data=PanelDataBoxes(page,panel,panelIndex);
  const auto glyphs=StateGlyphTexts(page,panel,pages);
  for (auto& item : result) {
    item.geometry=LegendBoxClearingPanelContent(
        page,panel,pages,panelIndex,item.geometry);
    Need(!BoxesOverlap(item.geometry,label),
         "scientific legend overlaps upper-left panel label");
    for (const auto& box : annotations)
      Need(!BoxesOverlap(item.geometry,box),
           "scientific legend overlaps scientific annotation");
    for (const auto& box : data)
      Need(!BoxesOverlap(item.geometry,box),
           "scientific legend overlaps scientific data or error envelope");
    for (const auto& glyph : glyphs)
      Need(!BoxesOverlap(item.geometry,TextInkBox(page,panel,glyph)),
           "scientific legend overlaps uncertainty-status glyph");
  }
  return result;
}

std::vector<ExpectedLegend> ExpectedCanvasLegends(const Page& page) {
  std::vector<ExpectedLegend> result;
  const int textPixels = BodyTextPixels(page);
  std::map<int, const Series*> classSamples;
  for (const auto& panel : page.panels) for (const auto& series : panel.series)
    classSamples.emplace(series.lineStyle, &series);
  if (page.role.find("balancing.activity.") == 0 && !classSamples.empty() &&
      !InFrameClassKey(page)) {
    ExpectedLegend legend{{.05, ClassLegendBottom(classSamples.size()),
                           .99, .925},
                          ClassLegendColumns(classSamples.size()),
                          double(textPixels), true, .64, {}};
    for (const auto& item : classSamples) {
      legend.entries.push_back(
          {item.second->label, "l", item.second,
           0., item.second->lineStyle, true});
    }
    result.push_back(std::move(legend));
  }
  return result;
}
std::vector<ExpectedText> ClassKeyTexts(const Page& page) {
  (void)page;
  return {};
}
std::vector<ExpectedText> CanvasPanelTitleTexts(const Page& page) {
  // A title can extend above its TPad even when the page has ample space.
  // Preserve its physical anchor and font, but paint on the parent canvas
  // so neutral superscripts, overbars and primed states are not clipped.
  std::vector<ExpectedText> result;
  for (const auto& panel : page.panels) {
    if (panel.title.empty()) continue;
    const std::string title = SemanticPanelTitle(panel.title);
    if (title.empty()) continue;
    const double width = panel.geometry[2] - panel.geometry[0];
    const double height = panel.geometry[3] - panel.geometry[1];
    result.push_back(TextExpectation(title,
        panel.geometry[0] + width * PanelTitleX(panel),
        panel.geometry[1] + height * PanelTitleY(page, panel),
        panel.reusePanel.empty() ? BodyTextPixels(page) + 1 : 15));
  }
  return result;
}
void VerifyCanvasTitleBounds(TCanvas& canvas, const Page& page) {
  canvas.cd();
  const double width = std::abs(canvas.XtoPixel(canvas.GetX2()) -
                                canvas.XtoPixel(canvas.GetX1()));
  const double height = std::abs(canvas.YtoPixel(canvas.GetY2()) -
                                 canvas.YtoPixel(canvas.GetY1()));
  for (const auto& title : CanvasPanelTitleTexts(page)) {
    TLatex text;
    text.SetTextFont(43); text.SetTextSize(title.size);
    text.SetTitle(title.text.c_str());
    UInt_t w = 0, h = 0;
    text.GetBoundingBox(w, h);
    Need(title.x * width >= 2 && title.y * height >= 2 &&
         (1-title.x) * width >= w + 2 &&
         (1-title.y) * height >= h + 2,
         ("panel title exceeds the parent canvas: " + title.text).c_str());
  }
}
std::string LogBoundaryLabel(double value) {
  const int exponent=static_cast<int>(std::floor(std::log10(value)+1.e-12));
  const double coefficient=value/std::pow(10.,exponent);
  if (std::abs(coefficient-1.)<1.e-10) return "10^{"+std::to_string(exponent)+"}";
  std::ostringstream text;
  text << std::setprecision(4) << coefficient << "#times10^{" << exponent << "}";
  return text.str();
}
double SharedStackYTitleX(const Page& page) {
  // Pixel-font metrics must not depend on whichever panel is current during
  // drawing or cold readback. Restore that pad after measuring on a fixed pad.
  TVirtualPad::TContext context;
  TCanvas metrics("shared_axis_text_metrics", "", 600, 600);
  metrics.SetCanvasSize(600, 600);
  double anchor = 1., tickLeft = page.width, titleDepth = 0.;
  for (const auto& panel : page.panels) {
    if (!SharedStackYTitle(page, panel)) continue;
    const double width = panel.geometry[2] - panel.geometry[0];
    TLatex text;
    text.SetTextFont(43);
    if (!panel.yTitle.empty()) {
      anchor = std::min(anchor, panel.geometry[0] +
          YTitleX(page, panel) * width);
      text.SetTextSize(BodyTextPixels(page));
      text.SetTitle(panel.yTitle.c_str());
      UInt_t w = 0, h = 0;
      text.GetBoundingBox(w, h);
      // The complete unrotated line box bounds the rotated title's ink plus
      // approximately 0.3 text height of clearance in the vector exporter.
      titleDepth = std::max(titleDepth, double(h));
    }
    if (SharedRightAxis(panel)) continue;
    text.SetTextSize(YTickTextPixels(page, panel));
    for (const auto& tick : YMajorTicks(page, panel)) {
      text.SetTitle(tick.label.c_str());
      UInt_t w = 0, h = 0;
      text.GetBoundingBox(w, h);
      tickLeft = std::min(tickLeft, page.width *
          (panel.geometry[0] + YTickLabelX(page, panel) * width) - w);
    }
  }
  Need(titleDepth > 0., "shared y-title text metrics are unavailable");
  anchor = std::min(anchor, (tickLeft - titleDepth) / page.width);
  Need(anchor * page.width >= 2.,
       "shared y title has no tick clearance inside the canvas");
  return anchor;
}
std::vector<ExpectedText> CanvasSupplementTexts(const Page& page) {
  std::vector<ExpectedText> result;
  bool nonpositiveRatio=false, undefinedRatio=false;
  for (const Panel& panel:page.panels) {
    if (!panel.logY || !(panel.id.rfind("lower.",0)==0 ||
        panel.id.rfind("correlation.compare.",0)==0 || panel.id=="g9.ratio")) continue;
    for (const Series& series:panel.series)
      for (const Point& point:series.points) {
        nonpositiveRatio |= point.state=="LOG_NONPOSITIVE";
        undefinedRatio |= point.state=="MISSING_VALUE";
      }
  }
  if (ShowOperationalNotes(page) && (nonpositiveRatio || undefinedRatio)) {
    const std::string note = nonpositiveRatio && undefinedRatio ?
        "Ratio gaps: undefined or nonpositive on log axes; signed values saved in ROOT" :
        nonpositiveRatio ?
        "Nonpositive ratios not shown on log axes; signed values saved in ROOT" :
        "Ratio gaps: undefined reference division; see ROOT flags";
    result.push_back(TextExpectation(note,.015,.015,16,kGray+2));
  }
  // Paint seam labels on the canvas so an adjacent pad cannot clip them.
  for (const Panel& panel : page.panels) {
    const double width=panel.geometry[2]-panel.geometry[0];
    const double height=panel.geometry[3]-panel.geometry[1];
    const double x=panel.geometry[0]+width*(panel.margins[0]-.008);
    if (page.role=="multiplicity.composite" && panel.id=="lower.ratio") {
      std::ostringstream label;
      label << std::setprecision(6) << panel.yHigh;
      result.push_back(TextExpectation(label.str(),x,
          panel.geometry[3]-height*panel.margins[3],BodyTextPixels(page),1,32));
    }
    if (page.role.rfind("correlations.",0)==0 && panel.logY &&
        panel.margins[2]==0. && !SharedRightAxis(panel))
      result.push_back(TextExpectation(LogBoundaryLabel(panel.yLow),x,
          panel.geometry[1],BodyTextPixels(page),1,32));
  }
  if (page.role.rfind("balancing.",0)==0 ||
      page.role.rfind("correlations.",0)==0) {
    const bool teaching=std::any_of(page.panels.begin(),page.panels.end(),
        [](const Panel& panel) {
          return panel.id.rfind("correlation.teaching.",0)==0 &&
                 panel.uncertaintyDisplay=="CENTERS_ONLY";
        });
    bool exactZero=false, withheld=false;
    for (const Panel& panel : page.panels)
      for (const Series& series : panel.series)
        for (const Point& point : series.points) {
          if (point.state!="DRAW") continue;
          exactZero |= point.uncertaintyStatus=="AVAILABLE_ZERO_DISPERSION";
          withheld |= !std::isfinite(point.error);
        }
    std::string note;
    if (teaching) {
      const std::string disclosure=
          "Statistical errors omitted for display; K10 errors and covariance "
          "saved in ROOT";
      Need(page.information.size()>=disclosure.size() &&
           page.information.compare(page.information.size()-disclosure.size(),
                                    disclosure.size(),disclosure)==0,
           "centers-only teaching disclosure absent");
      note=disclosure;
    } else if (ShowOperationalNotes(page) && exactZero) {
      note="Exact-zero SE saved in ROOT";
    }
    if (ShowOperationalNotes(page) && withheld) note += (note.empty() ? "" : "; ") +
        std::string(page.role.rfind("balancing.", 0) == 0 &&
                    page.scientificHeader.empty() ?
                    "SE unavailable for unresolved ratios; see ROOT flags" :
                    "? = withheld SE");
    if (!note.empty())
      result.push_back(TextExpectation(
          note,.015,.045,teaching ? BodyTextPixels(page) : 18,kGray+2));
  }
  if (page.role=="multiplicity.composite") {
    if (page.scientificHeader.empty()) {
      const auto ratio=std::find_if(page.panels.begin(),page.panels.end(),
          [](const Panel& item){return item.id=="lower.ratio";});
      if (ratio!=page.panels.end() && !ratio->note.empty()) {
        Need(ratio->note==kP1WithheldSeDisclosure,
             "paper P1 withheld-SE disclosure differs");
      }
      return result;
    }
    const auto parent=std::find_if(page.panels.begin(),page.panels.end(),
        [](const Panel& item){return item.id=="upper.distribution";});
    if (parent!=page.panels.end() && !parent->note.empty())
      result.push_back(TextExpectation(parent->note,.015,.055,16));
    const auto ratio=std::find_if(page.panels.begin(),page.panels.end(),
        [](const Panel& item){return item.id=="lower.ratio";});
    if (ratio!=page.panels.end() && !ratio->note.empty())
      result.push_back(TextExpectation(ratio->note,.015,.035,16));
  }
  double stackBottom=1., stackTop=0.;
  std::string stackTitle;
  for (const auto& panel : page.panels) {
    if (!SharedStackYTitle(page,panel) || panel.yTitle.empty()) continue;
    Need(stackTitle.empty() || stackTitle==panel.yTitle,
         "shared y title differs across tune rows");
    stackTitle=panel.yTitle;
    const double height=panel.geometry[3]-panel.geometry[1];
    stackBottom=std::min(stackBottom,panel.geometry[1]+height*panel.margins[2]);
    stackTop=std::max(stackTop,panel.geometry[3]-height*panel.margins[3]);
  }
  if (!stackTitle.empty())
    result.push_back(TextExpectation(stackTitle,SharedStackYTitleX(page),
                                     (stackBottom+stackTop)/2,
                                     BodyTextPixels(page),1,23,90));
  if (SharedXTitle(page)) {
    double low=1., high=0., frameY=1.;
    std::string title;
    for (const Panel& panel : page.panels) {
      if (panel.xTitle.empty()) continue;
      Need(title.empty() || title==panel.xTitle,
           "shared x title differs across panels");
      title=panel.xTitle;
      const double width=panel.geometry[2]-panel.geometry[0];
      const double height=panel.geometry[3]-panel.geometry[1];
      low=std::min(low,panel.geometry[0]+width*panel.margins[0]);
      high=std::max(high,panel.geometry[2]-width*panel.margins[1]);
      frameY=std::min(frameY,panel.geometry[1]+height*panel.margins[2]);
    }
    if (!title.empty()) {
      const double y=page.role.rfind("correlations.",0)==0 ?
          frameY-2.8*BodyTextPixels(page)/page.height : CategoricalXTitleY(page);
      result.push_back(TextExpectation(title,(low+high)/2,y,
                                       BodyTextPixels(page),1,23));
    }
  }
  for (const Panel& panel : page.panels) {
    if (panel.id.rfind("lower.",0)!=0 ||
        !CategoricalAxis(page,panel) || panel.xTitle.empty() ||
        SharedXTitle(page)) continue;
    const double center=panel.geometry[0]+
        (panel.geometry[2]-panel.geometry[0])*
        (panel.margins[0]+1-panel.margins[1])/2;
    result.push_back(TextExpectation(panel.xTitle,center,
        CategoricalXTitleY(page),
        BodyTextPixels(page),1,23));
  }
  if (page.role=="spectra.signed_heavy") {
    Need(!page.title.empty(), "G9 visible signed-species title is absent");
    const auto upper=std::find_if(page.panels.begin(),page.panels.end(),
        [](const Panel& panel){return panel.id=="g9.absolute";});
    Need(upper!=page.panels.end(),"spectrum title lacks its absolute frame");
    const double x=upper->geometry[0]+upper->margins[0]*
        (upper->geometry[2]-upper->geometry[0]);
    const double y=upper->geometry[3]-upper->margins[3]*
        (upper->geometry[3]-upper->geometry[1])+.35*BodyTextPixels(page)/page.height;
    result.push_back(TextExpectation(page.title,x,y,22));
    std::size_t start=0,index=0;
    while (start<page.information.size() && page.panels.front().annotations.empty()) {
      const auto split=page.information.find("; ",start);
      result.push_back(TextExpectation(page.information.substr(start,
          split==std::string::npos ? split : split-start),
          .16,.10-.025*index,18));
      if (split==std::string::npos) break;
      start=split+2; ++index;
    }
  }
  return result;
}
std::set<int> BandColors(const TPad& pad) {
  std::set<int> colors;
  TIter next(pad.GetListOfPrimitives());
  while (auto* object = next()) {
    if (auto* child = dynamic_cast<TPad*>(object)) {
      const auto nested = BandColors(*child);
      colors.insert(nested.begin(), nested.end());
    } else if (auto* graph = dynamic_cast<TGraphErrors*>(object)) {
      if (std::string(graph->GetTitle()).rfind("band:", 0) == 0)
        colors.insert(graph->GetFillColor());
    }
  }
  return colors;
}
std::string BandAlphaCommand(const TPad& pad) {
  std::ostringstream command;
  for (const int color : BandColors(pad))
    command << "gROOT->GetColor(" << color << ")->SetAlpha(0.12f);";
  return command.str();
}
void WriteCanvas(TCanvas& canvas, const std::string& name) {
  // ROOT 6.30 omits unchanged palettes and drops alpha when reading them.
  // Carry the palette explicitly. The first paint restores only band opacity.
  TColor::DefinedColors();
  auto* colors = gROOT->GetListOfColors();
  TExec alpha("band_alpha", BandAlphaCommand(canvas).c_str());
  canvas.GetListOfPrimitives()->AddFirst(&alpha);
  canvas.GetListOfPrimitives()->Add(colors);
  const auto written = canvas.Write(name.c_str());
  canvas.GetListOfPrimitives()->Remove(colors);
  canvas.GetListOfPrimitives()->Remove(&alpha);
  Need(written > 0, "cannot write named TCanvas");
}
void VerifyBandAlpha(const TCanvas& canvas) {
  const auto* alpha = dynamic_cast<TExec*>(
      canvas.GetListOfPrimitives()->First());
  Need(alpha && std::string(alpha->GetName()) == "band_alpha" &&
       alpha->GetTitle() == BandAlphaCommand(canvas),
       "canvas band-opacity restoration differs");
  // Validate the stored paint command without evaluating arbitrary ROOT code.
  for (const int index : BandColors(canvas)) {
    auto* color = gROOT->GetColor(index);
    Need(color != nullptr, "canvas band color is absent");
    color->SetAlpha(.12f);
  }
}
void VerifyCanvasArchive(const std::filesystem::path& output,
                         const std::filesystem::path& record,
                         const std::vector<Page>& pages) {
  TFile archive((output / "canvases.root").string().c_str(), "READ");
  Need(!archive.IsZombie(), "cannot reopen canvas archive");
  std::set<std::string> expected{"drawing_record"}, observed;
  for (const auto& page : pages) expected.insert(CanvasName(page));
  TIter iterator(archive.GetListOfKeys());
  while (const auto* object = iterator()) {
    const auto* key = dynamic_cast<const TKey*>(object);
    Need(key != nullptr && key->GetCycle() == 1 &&
         observed.insert(key->GetName()).second,
         "canvas archive duplicate key/cycle");
  }
  Need(observed == expected, "canvas archive exact object set differs");
  const auto* archivedRecord =
      dynamic_cast<TObjString*>(archive.Get("drawing_record"));
  Need(archivedRecord != nullptr &&
       archivedRecord->GetString().Data() == ReadBytes(record),
       "canvas archive drawing record differs");
  for (const auto& page : pages) {
    const std::string name = CanvasName(page);
    auto* canvas = dynamic_cast<TCanvas*>(archive.Get(name.c_str()));
    Need(canvas != nullptr, "named TCanvas is absent from archive");
    VerifyBandAlpha(*canvas);
    const auto* identity = dynamic_cast<TNamed*>(
        canvas->GetListOfPrimitives()->FindObject("drawing_identity"));
    Need(identity != nullptr &&
         identity->GetTitle() == PageIdentity(page),
         "TCanvas identities/values/statuses differ from drawing record");
    Need(canvas->GetTitle() == page.role,
         "TCanvas role differs from drawing record");
    std::set<std::string> expectedPads, observedPads;
    for (std::size_t panelIndex = 0; panelIndex < page.panels.size();
         ++panelIndex) {
      const Panel& panel = page.panels[panelIndex];
      const std::string padName = PadName(panelIndex, panel);
      expectedPads.insert(padName);
      const auto* pad = dynamic_cast<TPad*>(
          canvas->GetListOfPrimitives()->FindObject(padName.c_str()));
      Need(pad != nullptr && pad->GetTitle() == panel.id,
           "named scientific TPad is absent or differs");
      Need(StoredFloatClose(pad->GetXlowNDC(), panel.geometry[0]) &&
           StoredFloatClose(pad->GetYlowNDC(), panel.geometry[1]) &&
           StoredFloatClose(pad->GetWNDC(), panel.geometry[2] - panel.geometry[0]) &&
           StoredFloatClose(pad->GetHNDC(), panel.geometry[3] - panel.geometry[1]) &&
           StoredFloatClose(pad->GetLeftMargin(), panel.margins[0]) &&
           StoredFloatClose(pad->GetRightMargin(), panel.margins[1]) &&
           StoredFloatClose(pad->GetBottomMargin(), panel.margins[2]) &&
           StoredFloatClose(pad->GetTopMargin(), panel.margins[3]) &&
           pad->GetLogx() == panel.logX && pad->GetLogy() == panel.logY &&
           pad->GetTickx() == 1 && pad->GetTicky() == 1 &&
           pad->GetFillColor() == 0 && pad->GetBorderMode() == 0,
           "scientific TPad geometry/style differs from drawing record");
      const auto* frame = dynamic_cast<TH1F*>(
          pad->GetListOfPrimitives()->FindObject(FrameName(panelIndex).c_str()));
      Need(frame != nullptr && std::string(frame->GetTitle()).empty() &&
           Close(frame->GetXaxis()->GetXmin(), panel.xLow) &&
           Close(frame->GetXaxis()->GetXmax(), panel.xHigh) &&
           Close(frame->GetMinimum(), panel.yLow) &&
           Close(frame->GetMaximum(), panel.yHigh),
           "scientific frame ranges differ from drawing record");
      std::set<std::string> observedHistograms;
      std::size_t framePrimitiveCount = 0;
      TIter topologyIterator(pad->GetListOfPrimitives());
      while (const auto* primitive = topologyIterator()) {
        const std::string className = primitive->IsA()->GetName();
        Need(className == "TFrame" || className == "TH1F" ||
             className == "TGraphErrors" || className == "TLatex" ||
             className == "TLegend" || className == "TLine",
             "scientific TPad primitive class differs from drawing record");
        if (className == "TFrame") ++framePrimitiveCount;
        if (className == "TH1F")
          Need(observedHistograms.insert(primitive->GetName()).second,
               "scientific frame object set differs from drawing record");
      }
      Need(framePrimitiveCount == 1 &&
           observedHistograms == std::set<std::string>{
               FrameName(panelIndex), FrameName(panelIndex) + "_copy"},
           "scientific frame object set differs from drawing record");
      const bool inset = !panel.reusePanel.empty();
      if (inset)
        Need(pad->GetFillColor() == 0 && pad->GetFillStyle() == 4000 &&
             pad->GetFrameFillColor() == kWhite &&
             pad->GetFrameFillStyle() == 1001 &&
             pad->GetFrameLineWidth() == 1,
             "percentile inset transparent margin/white frame differs");
      const int textPixels = BodyTextPixels(page);
      const double baseLabelSize = inset ? .055 : textPixels;
      const double expectedXLabelSize =
          (panel.xTitle.empty() || !panel.ticks.empty()) ? 0 : baseLabelSize;
      const bool categoricalAxis = CategoricalAxis(page, panel);
      const bool p1MainAxis = page.role == "multiplicity.composite" &&
          (panel.id == "upper.distribution" || panel.id == "lower.ratio");
      const auto yLabelPolicy = JoinedYAxisLabelPolicy(page, panel, inset);
      const int expectedXDivisions = p1MainAxis ? 507 : inset ? 510 : 505;
      const bool xDivisionsMatch = categoricalAxis
          ? frame->GetXaxis()->GetNdivisions() % 1000000 == 0
          : frame->GetXaxis()->GetNdivisions() % 1000000 ==
                expectedXDivisions;
      if (!xDivisionsMatch) {
        throw std::runtime_error(
            "scientific frame x-axis divisions differ from drawing record: observed=" +
            std::to_string(frame->GetXaxis()->GetNdivisions()) +
            ", expected=" + std::to_string(
                categoricalAxis ? 0 : expectedXDivisions));
      }
      Need(frame->GetXaxis()->GetLabelFont() == (inset ? 42 : 43) &&
           frame->GetYaxis()->GetLabelFont() == (inset ? 42 : 43) &&
           frame->GetXaxis()->GetTitleFont() == (inset ? 42 : 43) &&
           frame->GetYaxis()->GetTitleFont() == (inset ? 42 : 43) &&
           StoredFloatClose(frame->GetXaxis()->GetLabelSize(), expectedXLabelSize) &&
           StoredFloatClose(frame->GetYaxis()->GetLabelSize(), 0.) &&
           StoredFloatClose(frame->GetYaxis()->GetTickLength(), YAxisTickLength(page)) &&
           StoredFloatClose(frame->GetXaxis()->GetTitleSize(), inset ? .062 : textPixels) &&
           StoredFloatClose(frame->GetYaxis()->GetTitleSize(), inset ? .060 : textPixels) &&
           frame->GetYaxis()->GetNdivisions() % 1000000 ==
               YAxisDivisions(page, panel, inset) &&
           !frame->GetYaxis()->GetMoreLogLabels() &&
           frame->GetYaxis()->GetNoExponent() ==
             FullYAxisTickValues(page, panel) &&
           AxisLabelSuppressed(*frame->GetYaxis(), 1) ==
             yLabelPolicy.suppressFirst &&
           AxisLabelSuppressed(*frame->GetYaxis(), -1) ==
             yLabelPolicy.suppressLast &&
           (page.role != "multiplicity.composite" ||
            StoredFloatClose(frame->GetXaxis()->GetTickLength(),
                p1MainAxis ? .025 : .03)) &&
           (!categoricalAxis ||
            StoredFloatClose(frame->GetXaxis()->GetTickLength(), 0.)) &&
           StoredFloatClose(frame->GetXaxis()->GetTitleOffset(), inset ? 1.02 : 1.25) &&
           StoredFloatClose(frame->GetYaxis()->GetTitleOffset(), inset ? 1.05 : 1.6) &&
           std::string(frame->GetXaxis()->GetTitle()) == (inset ? panel.xTitle : "") &&
           std::string(frame->GetYaxis()->GetTitle()) == (inset ? panel.yTitle : ""),
           "scientific frame axis style differs from drawing record");
      std::map<std::string, const ExpectedGraph*> expectedGraphs;
      const auto selected = SelectedSeries(page, panel, pages);
      std::vector<std::vector<ExpectedGraph>> expectedStorage;
      expectedStorage.reserve(selected.size());
      for (std::size_t seriesIndex = 0; seriesIndex < selected.size(); ++seriesIndex) {
        expectedStorage.push_back(ExpectedGraphs(
            page, panel, *selected[seriesIndex], panelIndex, seriesIndex));
        for (const ExpectedGraph& graph : expectedStorage.back()) {
          Need(expectedGraphs.emplace(graph.name, &graph).second,
               "duplicate expected scientific graph name");
        }
      }
      std::set<std::string> observedGraphs;
      TIter primitiveIterator(pad->GetListOfPrimitives());
      while (const auto* primitive = primitiveIterator()) {
        const auto* graph = dynamic_cast<const TGraphErrors*>(primitive);
        if (graph == nullptr) continue;
        const auto found = expectedGraphs.find(graph->GetName());
        Need(found != expectedGraphs.end() &&
             observedGraphs.insert(graph->GetName()).second,
             "scientific graph object set differs from drawing record");
        VerifyGraph(*graph, *found->second, inset);
        std::string drawOption = primitiveIterator.GetOption();
        std::transform(drawOption.begin(), drawOption.end(), drawOption.begin(),
                       [](unsigned char c) { return std::tolower(c); });
        const auto same = drawOption.find("same");
        if (same != std::string::npos) drawOption.erase(same, 4);
        drawOption.erase(std::remove_if(drawOption.begin(), drawOption.end(),
                         [](unsigned char c) { return std::isspace(c); }),
                         drawOption.end());
        const bool errorGraph = found->second->title.rfind("points:", 0) == 0;
        const bool band = found->second->title.rfind("band:", 0) == 0;
        const bool markers = found->second->open || found->second->title.rfind("dense_markers:", 0) == 0;
        const std::string expectedOption = band ? "3" : errorGraph ?
            (panel.uncertaintyDisplay == "CENTERS_ONLY" ? "px" :
             inset || found->second->dense ? "px" : "pz") :
            markers ? "p" : "l";
        Need(drawOption == expectedOption,
             "scientific uncertainty drawing option differs from drawing record");
      }
      Need(observedGraphs.size() == expectedGraphs.size(),
           "scientific graph object set differs from drawing record");
      std::vector<const TLine*> actualGuides;
      TIter guideIterator(pad->GetListOfPrimitives());
      while (const auto* primitive = guideIterator()) {
        if (const auto* line = dynamic_cast<const TLine*>(primitive))
          actualGuides.push_back(line);
      }
      std::vector<const Guide*> expectedGuides;
      for (const auto& guide : panel.guides) {
        if (inset && guide.id.rfind("class.", 0) == 0 &&
            guide.x1 < panel.xLow) continue;
        if (!(guide.x2 < panel.xLow || guide.x1 > panel.xHigh))
          expectedGuides.push_back(&guide);
      }
      const auto boundaries = categoricalAxis ? CategoryBoundaries(panel) :
          std::vector<double>{};
      const std::size_t dividers = panel.categoryDividers && boundaries.size() > 1 ?
          boundaries.size() - 2 : 0;
      const auto yTicks = SharedRightAxis(panel) ?
          std::vector<YMajorTick>{} : YMajorTicks(page, panel);
      Need(actualGuides.size() == expectedGuides.size() + yTicks.size() +
           2 * boundaries.size() + dividers,
           "scientific guide object set differs from drawing record");
      const double yTickInnerX = panel.logX ?
          panel.xLow * std::pow(panel.xHigh / panel.xLow, .012*SingleSpeciesWidthScale(page)) :
          panel.xLow + .012*SingleSpeciesWidthScale(page) * (panel.xHigh - panel.xLow);
      for (std::size_t index = 0; index < yTicks.size(); ++index) {
        const TLine& tick = *actualGuides[index];
        Need(SameBinary64(tick.GetX1(), panel.xLow) &&
             SameBinary64(tick.GetX2(), yTickInnerX) &&
             SameBinary64(tick.GetY1(), yTicks[index].value) &&
             SameBinary64(tick.GetY2(), yTicks[index].value) &&
             tick.GetLineColor() == kBlack &&
             tick.GetLineStyle() == 1 && tick.GetLineWidth() == 1,
             "scientific y-axis major tick differs from drawing record");
      }
      for (std::size_t index = 0; index < boundaries.size(); ++index) {
        const std::size_t start = yTicks.size() + 2 * index +
            (panel.categoryDividers && index > 0 ? index - 1 : 0);
        for (int side = 0; side < 2; ++side) {
          const TLine& tick = *actualGuides[start + side];
          const bool top = side == 1;
          Need(SameBinary64(tick.GetX1(), boundaries[index]) &&
               SameBinary64(tick.GetX2(), boundaries[index]) &&
               SameBinary64(tick.GetY1(), top ? panel.yHigh : panel.yLow) &&
               SameBinary64(tick.GetY2(), CategoryTickInnerY(page, panel, top)) &&
               tick.GetLineColor() == kBlack &&
               tick.GetLineStyle() == 1 && tick.GetLineWidth() == 1,
               "categorical boundary tick geometry differs");
        }
        if (panel.categoryDividers && index > 0 &&
            index + 1 < boundaries.size()) {
          const TLine& divider = *actualGuides[start + 2];
          Need(SameBinary64(divider.GetX1(), boundaries[index]) &&
               SameBinary64(divider.GetX2(), boundaries[index]) &&
               SameBinary64(divider.GetY1(), panel.yLow) &&
               SameBinary64(divider.GetY2(), panel.yHigh) &&
               divider.GetLineColor() == kGray+1 &&
               divider.GetLineStyle() == 7 && divider.GetLineWidth() == 1,
               "categorical boundary divider geometry differs");
        }
      }
      for (std::size_t guideIndex = 0; guideIndex < expectedGuides.size();
           ++guideIndex) {
        const TLine& actual = *actualGuides[
            yTicks.size() + 2 * boundaries.size() + dividers + guideIndex];
        const Guide& guide = *expectedGuides[guideIndex];
        const bool insetClass = page.role == "multiplicity.composite" &&
            panel.id == "inset.monash_boundaries" &&
            guide.id.rfind("class.", 0) == 0;
        Need(SameBinary64(actual.GetX1(), guide.x1) &&
             SameBinary64(actual.GetX2(),
                 insetClass ? guide.x1 : guide.x2) &&
             SameBinary64(actual.GetY1(), guide.y1) &&
             SameBinary64(actual.GetY2(), guide.y2) &&
             actual.GetLineColor() == Color(guide.color) &&
             actual.GetLineStyle() == guide.style &&
             actual.GetLineWidth() == 1,
             "scientific guide coordinates/style differ from drawing record");
      }
      VerifyTexts(*pad->GetListOfPrimitives(),
                  ExpectedPanelTexts(page, panel, pages, panelIndex));
      VerifyLegends(*pad->GetListOfPrimitives(),
                    ExpectedPanelLegends(page, panel, pages, panelIndex));
    }
    std::size_t identityCount = 0;
    std::size_t observedPadCount = 0;
    TIter canvasIterator(canvas->GetListOfPrimitives());
    while (const auto* primitive = canvasIterator()) {
      const std::string className = primitive->IsA()->GetName();
      Need(className == "TPad" || className == "TLatex" ||
           className == "TLegend" || className == "TNamed" ||
           className == "TExec",
           "TCanvas primitive class differs from drawing record");
      const auto* pad = dynamic_cast<const TPad*>(primitive);
      if (pad != nullptr) {
        ++observedPadCount;
        Need(observedPads.insert(pad->GetName()).second,
             "scientific TPad object set differs from drawing record");
      }
      if (className == "TNamed") {
        Need(std::string(primitive->GetName()) == "drawing_identity",
             "TCanvas named primitive set differs from drawing record");
        ++identityCount;
      }
      if (className == "TExec")
        Need(primitive == canvas->GetListOfPrimitives()->First(),
             "unexpected canvas executable primitive");
    }
    Need(observedPads == expectedPads,
         "scientific TPad object set differs from drawing record");
    Need(observedPadCount == page.panels.size(),
         "scientific TPad object count differs from drawing record");
    Need(identityCount == 1,
         "TCanvas named primitive set differs from drawing record");
    std::vector<ExpectedText> canvasTexts;
    if (!page.scientificHeader.empty())
      canvasTexts.push_back(TextExpectation(page.scientificHeader,
          .015,.015,std::max(11, BodyTextPixels(page)-4), kGray+2));
    const auto classKey = ClassKeyTexts(page);
    canvasTexts.insert(canvasTexts.end(), classKey.begin(), classKey.end());
    const auto titles = CanvasPanelTitleTexts(page);
    canvasTexts.insert(canvasTexts.end(), titles.begin(), titles.end());
    const auto supplements = CanvasSupplementTexts(page);
    canvasTexts.insert(canvasTexts.end(), supplements.begin(), supplements.end());
    VerifyTexts(*canvas->GetListOfPrimitives(), canvasTexts);
    VerifyCanvasTitleBounds(*canvas, page);
    VerifyLegends(*canvas->GetListOfPrimitives(), ExpectedCanvasLegends(page));
  }
}
void Text(double x, double y, const std::string& label, int pixels, int color = 1) {
  TLatex text;
  text.SetNDC(); text.SetTextFont(43); text.SetTextSize(pixels);
  text.SetTextColor(color); text.SetLineWidth(1);
  text.DrawLatex(x, y, label.c_str());
}
void LineStyle(int style) {
  // ROOT PDF converts quarter-point pattern lengths to integer points.
  // Multiples of four keep every dash/gap nonzero in small printed legends.
  // Integer style identity still follows the authenticated 1 + class_id rule.
  static const std::array<const char*, 11> patterns = {{
    "80 8", "40 12", "24 8 12 8 4 8", "24 8 4 8 4 8", "12 8", "4 8",
    "40 8 12 8", "12 8 4 8", "4 16", "8 16", "4 20"}};
  if (style >= 2 && style <= 12) gStyle->SetLineStyleString(style,patterns[style-2]);
  if (style > 12) {
    std::string pattern = "40 12";
    for (int i=0; i<style-12; ++i) pattern += " 4 12";
    gStyle->SetLineStyleString(style,pattern.c_str());
  }
}
void Style(TGraphErrors& graph, const Series& series, bool dense) {
  graph.SetLineColor(Color(series.color)); graph.SetMarkerColor(Color(series.color));
  graph.SetMarkerStyle(Marker(series.marker));
  graph.SetMarkerSize(ScientificMarkerSize(series, dense));
  LineStyle(series.lineStyle);
  graph.SetLineStyle(series.lineStyle);
  graph.SetLineWidth(ScientificLineWidth(series));
}
void DrawPage(const Page& page, const std::filesystem::path& output,
              const std::vector<Page>& pages, TFile& archive) {
  const std::string canvasName = CanvasName(page);
  const int textPixels = BodyTextPixels(page);
  TCanvas canvas(canvasName.c_str(), page.role.c_str(), page.width, page.height);
  canvas.SetCanvasSize(page.width, page.height);
  // ROOT's PDF driver places the canvas on the requested physical paper.
  // Pixel dimensions only set aspect ratio; treating 100 px as one inch
  // clips every wide manuscript panel at the default A4 boundary.
  gStyle->SetPaperSize(PaperWidthCentimeters(page),
                       PaperWidthCentimeters(page) * page.height / page.width);
  // Destroy owned primitives before their canvas; ROOT removes pad references.
  std::vector<std::unique_ptr<TPad>> pads;
  std::vector<std::unique_ptr<TGraphErrors>> graphs;
  std::vector<std::unique_ptr<TLine>> lines;
  std::vector<std::unique_ptr<TLegend>> legends;
  canvas.SetFillColor(0);
  for (std::size_t index = 0; index < page.panels.size(); ++index) {
    const Panel& panel = page.panels[index];
    const bool inset = !panel.reusePanel.empty();
    const auto& g = panel.geometry;
    const std::string padName = PadName(index, panel);
    pads.emplace_back(std::make_unique<TPad>(padName.c_str(), panel.id.c_str(),
                                             g[0],g[1],g[2],g[3]));
    TPad& pad = *pads.back();
    pad.SetFillColor(0); pad.SetBorderMode(0); pad.SetTicks(1,1);
    if (inset) {
      // Keep the outer inset margin transparent so it cannot mask the parent
      // y axis.  The plotted frame itself stays white, preventing the two
      // spectra and their axis systems from being superimposed.
      pad.SetFillColor(0); pad.SetFillStyle(4000);
      pad.SetFrameFillColor(kWhite); pad.SetFrameFillStyle(1001);
      pad.SetFrameLineWidth(1);
    }
    pad.SetLeftMargin(panel.margins[0]); pad.SetRightMargin(panel.margins[1]);
    pad.SetBottomMargin(panel.margins[2]); pad.SetTopMargin(panel.margins[3]);
    pad.SetLogy(panel.logY); pad.SetLogx(panel.logX); pad.Draw(); pad.cd();
    const auto xFraction = [&](double value) {
      return panel.logX ? std::log(value/panel.xLow)/std::log(panel.xHigh/panel.xLow)
                        : (value-panel.xLow)/(panel.xHigh-panel.xLow);
    };
    TH1F* frame = pad.DrawFrame(panel.xLow, panel.yLow, panel.xHigh, panel.yHigh);
    frame->SetName(FrameName(index).c_str());
    frame->SetTitle(""); frame->SetStats(false);
    for (TAxis* axis : {frame->GetXaxis(), frame->GetYaxis()}) {
      axis->SetLabelFont(inset ? 42 : 43); axis->SetTitleFont(inset ? 42 : 43);
      axis->SetLabelSize(inset ? .055 : textPixels);
      axis->SetTitleSize(inset ? .062 : textPixels);
      axis->SetNdivisions(505); axis->SetMaxDigits(4);
      axis->SetTitleOffset(inset ? 1.02 : 1.25);
    }
    // ROOT's sub-decade auto-labels cluster at one end and its rounded
    // linear optimization can omit nearly the whole narrow range. Retain
    // its tick grid, but place deterministic, print-spaced numeric anchors.
    frame->GetYaxis()->SetMoreLogLabels(false);
    frame->GetYaxis()->SetNdivisions(YAxisDivisions(page, panel, inset));
    frame->GetYaxis()->SetLabelSize(0.);
    frame->GetYaxis()->SetTickLength(YAxisTickLength(page));
    if (FullYAxisTickValues(page, panel))
      frame->GetYaxis()->SetNoExponent(true);
    const auto yLabelPolicy = JoinedYAxisLabelPolicy(page, panel, inset);
    if (yLabelPolicy.suppressFirst)
      frame->GetYaxis()->ChangeLabel(1, -1., 0.);
    if (yLabelPolicy.suppressLast)
      frame->GetYaxis()->ChangeLabel(-1, -1., 0.);
    if (page.role == "multiplicity.composite") {
      const bool mainAxis = panel.id == "upper.distribution" ||
          panel.id == "lower.ratio";
      if (mainAxis) frame->GetXaxis()->SetNdivisions(507);
      if (panel.id == "upper.distribution")
        frame->GetYaxis()->SetNdivisions(509);
      frame->GetXaxis()->SetTickLength(
          mainAxis ? .025 : .03);
    }
    if (CategoricalAxis(page, panel)) {
      // Draw only category boundary ticks, never center or minor ticks.
      frame->GetXaxis()->SetNdivisions(0, false);
      frame->GetXaxis()->SetTickLength(0);
    }
    frame->GetXaxis()->SetTitle("");
    if (panel.xTitle.empty()) frame->GetXaxis()->SetLabelSize(0);
    frame->GetYaxis()->SetTitleOffset(1.6);
    frame->GetYaxis()->SetTitle("");
    if (inset) {
      frame->GetXaxis()->SetTitle(panel.xTitle.c_str());
      frame->GetYaxis()->SetTitle(panel.yTitle.c_str());
      frame->GetXaxis()->SetNdivisions(510);
      frame->GetYaxis()->SetNdivisions(503);
      frame->GetYaxis()->SetTitleSize(.060);
      frame->GetYaxis()->SetTitleOffset(1.05);
    }
    if (!inset && !panel.yTitle.empty() && !SharedStackYTitle(page, panel)) {
      TLatex label; label.SetNDC(); label.SetTextFont(43); label.SetTextSize(textPixels);
      label.SetLineWidth(1);
      label.SetTextAngle(90); label.SetTextAlign(23);
      label.DrawLatex(YTitleX(page, panel),
                      (panel.margins[2]+1-panel.margins[3])/2,panel.yTitle.c_str());
    }
    if (!SharedRightAxis(panel)) {
      const double yTickInnerX = panel.logX ?
          panel.xLow * std::pow(panel.xHigh / panel.xLow, .012*SingleSpeciesWidthScale(page)) :
          panel.xLow + .012*SingleSpeciesWidthScale(page) * (panel.xHigh - panel.xLow);
      for (const auto& tick : YMajorTicks(page, panel)) {
        TLatex label; label.SetNDC(); label.SetTextFont(43);
        label.SetTextSize(YTickTextPixels(page, panel));
        label.SetTextAlign(YTickTextAlign(page, panel, tick.value));
        label.SetLineWidth(1);
        label.DrawLatex(YTickLabelX(page, panel),
                        YTickLabelY(panel, tick.value), tick.label.c_str());
        lines.emplace_back(std::make_unique<TLine>(
            panel.xLow, tick.value, yTickInnerX, tick.value));
        lines.back()->SetLineColor(kBlack);
        lines.back()->SetLineStyle(1);
        lines.back()->SetLineWidth(1);
        lines.back()->Draw();
      }
    }
    if (!panel.ticks.empty()) {
      frame->GetXaxis()->SetLabelSize(0);
      const double frameWidth = 1 - panel.margins[0] - panel.margins[1];
      for (const auto& tick : panel.ticks) {
        const bool rotate = RotateCategoryLabels(page, panel);
        TLatex label; label.SetNDC(); label.SetTextFont(43);
        label.SetLineWidth(1);
        label.SetTextSize(inset ? 14 : CategoryTextPixels(page));
        label.SetTextAngle(rotate ? 90 : 0);
        label.SetTextAlign(SpeciesCategoryAxis(page) ? 21 : rotate ? 32 : 23);
        const double x = panel.margins[0] + frameWidth * xFraction(tick.first) +
            JoinedEndLabelOffset(page, panel, tick.first);
        label.DrawLatex(x, CategoryLabelY(page, panel), tick.second.c_str());
      }
    }
    if (CategoricalAxis(page, panel)) {
      for (double boundary : CategoryBoundaries(panel)) {
        for (int side = 0; side < 2; ++side) {
          const bool top = side == 1;
          lines.emplace_back(std::make_unique<TLine>(
              boundary, top ? panel.yHigh : panel.yLow,
              boundary, CategoryTickInnerY(page, panel, top)));
          lines.back()->SetLineColor(kBlack);
          lines.back()->SetLineStyle(1);
          lines.back()->SetLineWidth(1);
          lines.back()->Draw();
        }
        if (panel.categoryDividers && boundary > panel.xLow &&
            boundary < panel.xHigh) {
          lines.emplace_back(std::make_unique<TLine>(
              boundary, panel.yLow, boundary, panel.yHigh));
          lines.back()->SetLineColor(kGray+1);
          LineStyle(7);
          lines.back()->SetLineStyle(7);
          lines.back()->SetLineWidth(1);
          lines.back()->Draw();
        }
      }
    }
    const std::vector<const Series*> selected = SelectedSeries(page, panel, pages);
    const double frameWidth = 1 - panel.margins[0] - panel.margins[1];
    for (double coordinate : StatusRailCoordinates(page, panel, pages)) {
      TLatex status; status.SetNDC(); status.SetTextFont(43);
      status.SetTextSize(inset ? 11 : textPixels - 2);
      status.SetTextColor(kGray + 2); status.SetTextAlign(22);
      status.DrawLatex(panel.margins[0] + frameWidth * xFraction(coordinate),
                       StatusRailY(page, panel), "#times");
    }
    if (page.role == "multiplicity.composite" &&
        panel.id == "upper.distribution" && panel.annotations.empty()) {
      const auto lines = P1InformationLines(page);
      for (std::size_t i = 0; i < lines.size(); ++i)
        Text(P1InformationX, kP1InformationY.at(i), lines[i],
             kP1InformationPixels.at(i));
    }
    if (!inset && !panel.xTitle.empty() && !SharedXTitle(page) &&
        !(CategoricalAxis(page,panel) && panel.id.rfind("lower.",0)==0)) {
      TLatex label; label.SetNDC(); label.SetTextFont(43);
      label.SetLineWidth(1);
      label.SetTextSize(textPixels);
      const bool p1 = page.role == "multiplicity.composite";
      label.SetTextAlign(p1 ? 33 : 23);
      label.DrawLatex(p1 ? 1-panel.margins[1] :
          (panel.margins[0]+1-panel.margins[1])/2,
          PanelXTitleY(page, panel),
          panel.xTitle.c_str());
    }
    bool drawn = false;
    for (std::size_t seriesIndex = 0; seriesIndex < selected.size(); ++seriesIndex) {
      const Series* entry = selected[seriesIndex];
      const Series& series = *entry;
      const bool histogram = series.mode == "histogram";
      const bool dense = histogram && series.points.size() > 40;
      const auto expected = ExpectedGraphs(page, panel, series, index, seriesIndex);
      if (expected.empty()) continue;
      drawn = true;
      for (const auto& item : expected) {
        graphs.emplace_back(std::make_unique<TGraphErrors>());
        auto& graph = *graphs.back();
        Style(graph, series, item.dense);
        if (item.open) {
          graph.SetMarkerStyle(item.marker());
          graph.SetMarkerSize(item.markerSize());
        }
        graph.SetName(item.name.c_str()); graph.SetTitle(item.title.c_str());
        for (std::size_t i = 0; i < item.x.size(); ++i) {
          graph.SetPoint(i, item.x[i], item.y[i]);
          graph.SetPointError(i, item.ex[i], item.ey[i]);
        }
        if (inset) { graph.SetMarkerSize(0); graph.SetLineWidth(2); }
        if (item.title.rfind("band:", 0) == 0) {
          graph.SetFillColorAlpha(Color(series.color), .12);
          graph.SetFillStyle(1001); graph.Draw("3 SAME");
        } else if (item.title.rfind("points:", 0) == 0) {
          graph.Draw(panel.uncertaintyDisplay == "CENTERS_ONLY" || dense || inset
                         ? "PX SAME" : "PZ SAME");
        } else if (item.open || item.title.rfind("dense_markers:", 0) == 0) {
          graph.Draw("P SAME");
        } else graph.Draw("L SAME");
      }
    }
    if (!drawn) {
      TLatex status;
      status.SetNDC(); status.SetTextFont(43); status.SetTextSize(textPixels);
      status.SetTextAlign(22);
      status.DrawLatex(.5, BlankStatusY(page,panel),
                       panel.status == "NOT_MATERIALIZED"
                           ? "NOT_MATERIALIZED"
                           : panel.status == "PRESENT_UNDEFINED"
                               ? "PRESENT / UNDEFINED"
                           : panel.status == "PRESENT_NO_DRAWABLE_CENTER"
                               ? "PRESENT / NO REGULAR DRAW"
                           : panel.logY && panel.status == "AVAILABLE"
                               ? "No positive values on logarithmic axis"
                               : "Unavailable projection");
      if (!panel.note.empty()) {
        status.SetTextSize(std::max(12, textPixels - 3));
        status.SetTextColor(kGray + 2);
        const auto lines=StatusNoteLines(panel.note);
        for (std::size_t i=0;i<lines.size();++i)
          status.DrawLatex(.5, BlankNoteY(page,panel)-BlankNoteStep(page,panel)*i,
                           lines[i].c_str());
      }
    }
    for (const auto& item : ExpectedPanelLegends(page, panel, pages, index)) {
      const auto& box=item.geometry;
      legends.emplace_back(std::make_unique<TLegend>(box[0],box[1],box[2],box[3]));
      auto& legend=*legends.back();
      legend.SetBorderSize(0); legend.SetFillStyle(0); legend.SetTextFont(43);
      legend.SetTextSize(item.textSize); legend.SetMargin(item.margin);
      legend.SetNColumns(item.columns);
      for (const auto& entry : item.entries) {
        graphs.emplace_back(std::make_unique<TGraphErrors>());
        Style(*graphs.back(),*entry.series,false);
        graphs.back()->SetLineStyle(entry.lineStyle);
        graphs.back()->SetLineWidth(entry.neutralColor ? ScientificLineWidth(*entry.series) : 1);
        graphs.back()->SetMarkerSize(entry.markerSize);
        if (entry.neutralColor) {
          graphs.back()->SetLineColor(kBlack);
          graphs.back()->SetMarkerColor(kBlack);
        }
        legend.AddEntry(graphs.back().get(),entry.label.c_str(),entry.option.c_str());
      }
      legend.Draw();
    }
    for (const auto& guide : panel.guides) {
      // Receipt guides outside the displayed support stay in the machine record.
      if (guide.x2 < panel.xLow || guide.x1 > panel.xHigh) continue;
      const bool insetClass = page.role == "multiplicity.composite" &&
          panel.id == "inset.monash_boundaries" &&
          guide.id.rfind("class.", 0) == 0;
      if (insetClass && guide.x1 < panel.xLow) continue;
      lines.emplace_back(std::make_unique<TLine>(
          guide.x1,guide.y1,insetClass ? guide.x1 : guide.x2,guide.y2));
      LineStyle(guide.style);
      lines.back()->SetLineColor(Color(guide.color)); lines.back()->SetLineStyle(guide.style);
      lines.back()->Draw();
    }
    if (inset) {
      // Put the black histogram above the boundary guides, as HIST SAME did
      // in the original inset, without duplicating saved graph primitives.
      std::vector<TObject*> histogramLines;
      TIter primitives(pad.GetListOfPrimitives());
      while (auto* primitive = primitives())
        if (dynamic_cast<TGraphErrors*>(primitive) &&
            std::string(primitive->GetTitle()).rfind("line:", 0) == 0)
          histogramLines.push_back(primitive);
      for (auto* line : histogramLines) {
        pad.GetListOfPrimitives()->Remove(line);
        pad.GetListOfPrimitives()->Add(line, "L SAME");
      }
    }
    for (const auto& item : panel.annotations)
      Text(item.x,item.y,item.text,static_cast<int>(item.size));
    for (const auto& item : InsetClassTexts(page, panel)) {
      TLatex label; label.SetNDC(); label.SetTextFont(43);
      label.SetLineWidth(1);
      label.SetTextSize(item.size); label.SetTextAlign(item.align);
      label.SetTextAngle(item.angle); label.SetTextColor(item.color);
      label.DrawLatex(item.x,item.y,item.text.c_str());
    }
    for (const auto& item : StateGlyphTexts(page, panel, pages))
      Text(item.x, item.y, item.text, static_cast<int>(item.size),
           item.color);
    if (drawn && DrawnPanelNote(page, panel)) {
      const bool upperNote = panel.id.rfind("upper.",0)==0 ||
                             panel.id == "g9.absolute";
      const double noteY = upperNote ? .89 : .025;
      Text(panel.margins[0], noteY, panel.note,
           inset ? 11 : textPixels-3, 1);
    }
    if (!inset) {
      const auto item = PanelLabelText(page, index);
      TLatex label;
      label.SetNDC(); label.SetTextFont(43); label.SetLineWidth(1);
      label.SetTextSize(item.size); label.SetTextAlign(item.align);
      label.SetTextColor(item.color); label.SetTextAngle(item.angle);
      label.DrawLatex(item.x, item.y, item.text.c_str());
    }
    pad.RedrawAxis(); canvas.cd();
  }
  if (!page.scientificHeader.empty())
    Text(.015,.015,page.scientificHeader,
         std::max(11,textPixels-4), kGray+2);
  std::map<int,const Series*> classSamples;
  for (const auto& panel : page.panels) for (const auto& series : panel.series)
    classSamples.emplace(series.lineStyle,&series);
  if (page.role.find("balancing.activity.")==0 && !classSamples.empty() &&
      !InFrameClassKey(page)) {
    legends.emplace_back(std::make_unique<TLegend>(
        .05, ClassLegendBottom(classSamples.size()), .99, .925));
    auto& legend=*legends.back();
    legend.SetNColumns(ClassLegendColumns(classSamples.size()));
    legend.SetBorderSize(0); legend.SetFillStyle(0);
    legend.SetTextFont(43); legend.SetTextSize(textPixels);
    legend.SetMargin(.64);
    for (const auto& item : classSamples) {
      graphs.emplace_back(std::make_unique<TGraphErrors>());
      Style(*graphs.back(),*item.second,false);
      graphs.back()->SetLineColor(kBlack);
      graphs.back()->SetMarkerColor(kBlack);
      graphs.back()->SetMarkerSize(0.);
      legend.AddEntry(graphs.back().get(),item.second->label.c_str(),"l");
    }
    legend.Draw();
  }
  for (const auto& item : ClassKeyTexts(page))
    Text(item.x, item.y, item.text, static_cast<int>(item.size));
  for (const auto& item : CanvasPanelTitleTexts(page))
    Text(item.x, item.y, item.text, static_cast<int>(item.size));
  for (const auto& item : CanvasSupplementTexts(page)) {
    TLatex label;
    label.SetNDC(); label.SetTextFont(43);
    label.SetLineWidth(1);
    label.SetTextSize(item.size); label.SetTextAlign(item.align);
    label.SetTextColor(item.color); label.SetTextAngle(item.angle);
    label.DrawLatex(item.x,item.y,item.text.c_str());
  }
  const std::string savedDash = gStyle->GetLineStyleString(2);
  if (page.role == "multiplicity.composite")
    gStyle->SetLineStyleString(2, "12 12");  // Original ROOT inset dash pattern.
  canvas.Modified(); canvas.Update(); canvas.cd();
  canvas.SaveAs((output/page.filename).string().c_str());
  TNamed identity("drawing_identity", PageIdentity(page).c_str());
  canvas.GetListOfPrimitives()->Add(&identity);
  archive.cd();
  WriteCanvas(canvas, canvasName);
  canvas.GetListOfPrimitives()->Remove(&identity);
  gStyle->SetLineStyleString(2, savedDash.c_str());
}
}  // namespace

int main(int argc, char** argv) {
  try {
    Need(argc == 4,
         "usage: render PLAN OUTPUT DRAWING_RECORD | render verify OUTPUT DRAWING_RECORD");
    gROOT->SetBatch(true); gStyle->SetOptStat(0); gErrorIgnoreLevel = kWarning;
    VerifyYAxisLabelPolicyFixtures();
    if (std::string(argv[1]) == "verify") {
      const std::filesystem::path output(argv[2]), record(argv[3]);
      const auto pages = ReadPlan(record, "/dev/null");
      VerifyCanvasArchive(output, record, pages);
      return 0;
    }
    const std::filesystem::path plan(argv[1]), output(argv[2]), record(argv[3]);
    Need(!std::filesystem::exists(output), "output collision");
    std::filesystem::create_directory(output);
    const auto pages = ReadPlan(plan, record);
    // ROOT serializes its file name into several directory/key records. A
    // stable relative name keeps staging-directory randomness out of bytes.
    std::filesystem::current_path(output);
    TFile archive("canvases.root", "CREATE");
    Need(!archive.IsZombie(), "cannot create canvas archive");
    for (const auto& page : pages) DrawPage(page, output, pages, archive);
    archive.cd();
    TObjString drawingRecord(ReadBytes(record).c_str());
    Need(drawingRecord.Write("drawing_record") > 0,
         "cannot write archived drawing record");
    archive.Close();
  } catch (const std::exception& error) {
    std::cerr << "ERROR: " << error.what() << '\n'; return 2;
  }
  return 0;
}
