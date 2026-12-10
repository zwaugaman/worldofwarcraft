// LEEROY's startup-only game clock. Network deadlines and health checks use real time.
#ifndef LEEROY_SIMULATION_CLOCK_H
#define LEEROY_SIMULATION_CLOCK_H

#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <limits>
#include <stdexcept>
#include <string>
#include <thread>
#ifdef _WIN32
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#endif

namespace SimulationClock
{
    using Steady = std::chrono::steady_clock;
    using System = std::chrono::system_clock;
    using Nanoseconds = std::chrono::nanoseconds;
    constexpr int64_t MaxEpochNanoseconds = std::numeric_limits<int64_t>::max() / 1000000 * 1000000;

    inline int64_t EpochNanoseconds(System::time_point point)
    {
        auto duration = point.time_since_epoch();
        auto seconds = std::chrono::duration_cast<std::chrono::seconds>(duration);
        if (duration <= System::duration::zero() || seconds.count() > MaxEpochNanoseconds / 1000000000)
            throw std::runtime_error("LEEROY_SIM_CLOCK timestamp is outside its supported range");
        auto base = seconds.count() * 1000000000;
        auto fraction = std::chrono::duration_cast<Nanoseconds>(duration - seconds).count();
        if (fraction > MaxEpochNanoseconds - base)
            throw std::runtime_error("LEEROY_SIM_CLOCK timestamp is outside its supported range");
        return base + fraction;
    }

    struct Clock
    {
        double Speed = 1;
        Steady::time_point RealStart = Steady::now();
        System::time_point SystemStart = System::now();
        System::time_point GameStart = SystemStart;
        Steady::time_point LastSave = RealStart;
        Steady::time_point NextSaveAttempt = RealStart;
        Steady::time_point FirstSaveFailure = Steady::time_point::min();
        std::filesystem::path File;

        Clock()
        {
            if (char const* value = std::getenv("LEEROY_SIM_SPEED"); value && *value)
            {
                char* end = nullptr;
                Speed = std::strtod(value, &end);
                if (end == value || *end || !std::isfinite(Speed) || Speed < 0.1 || Speed > 10)
                    throw std::runtime_error("LEEROY_SIM_SPEED must be a number from 0.1 to 10");
            }
            if (char const* value = std::getenv("LEEROY_SIM_CLOCK"); value && *value)
                File = value;
            if (Speed != 1 && File.empty())
                throw std::runtime_error("LEEROY_SIM_CLOCK is required when LEEROY_SIM_SPEED is not 1");
            if (!File.empty())
            {
                if (std::filesystem::exists(File))
                {
                    std::ifstream in(File);
                    std::string version, extra;
                    double oldSpeed = 0;
                    int64_t wall = 0, game = 0;
                    if (!(in >> version >> oldSpeed >> wall >> game) || (in >> extra) ||
                        version != "LEEROY_SIM_CLOCK_V1" || !std::isfinite(oldSpeed) || oldSpeed < 0.1 || oldSpeed > 10 || wall <= 0 || game <= 0 || wall > MaxEpochNanoseconds || game > MaxEpochNanoseconds)
                        throw std::runtime_error("Invalid LEEROY_SIM_CLOCK file: " + File.string());
                    // Offline time advances normally. Keep the saved world's epoch even when returning to 1x.
                    auto now = EpochNanoseconds(SystemStart);
                    auto offset = game - wall;
                    if ((offset > 0 && now > MaxEpochNanoseconds - offset) || (offset < 0 && now <= -offset))
                        throw std::runtime_error("Invalid LEEROY_SIM_CLOCK timestamp range: " + File.string());
                    GameStart = System::time_point(std::chrono::duration_cast<System::duration>(Nanoseconds(now + offset)));
                }
                Save(); // Publish the new speed before accepting clients.
            }
        }

        Steady::duration Elapsed() const
        {
            auto elapsed = std::chrono::duration<long double, std::nano>(Steady::now() - RealStart).count() * Speed;
            if (!std::isfinite(elapsed) || elapsed < 0 || elapsed > MaxEpochNanoseconds)
                throw std::runtime_error("LEEROY_SIM_CLOCK elapsed time is outside its supported range");
            return std::chrono::duration_cast<Steady::duration>(Nanoseconds(static_cast<int64_t>(elapsed)));
        }

        System::time_point SystemNow() const
        {
            auto base = EpochNanoseconds(GameStart);
            auto elapsed = std::chrono::duration_cast<Nanoseconds>(Elapsed()).count();
            if (elapsed > MaxEpochNanoseconds - base)
                throw std::runtime_error("LEEROY_SIM_CLOCK timestamp is outside its supported range");
            return System::time_point(std::chrono::duration_cast<System::duration>(Nanoseconds(base + elapsed)));
        }

        bool SaveOnce()
        {
            if (File.empty())
            {
                LastSave = Steady::now();
                return true;
            }
            // Validate before opening a temporary file, preserving the previous
            // confirmed checkpoint even if an epoch cannot be represented.
            auto wall = EpochNanoseconds(System::now());
            auto game = EpochNanoseconds(SystemNow());
            if (!File.parent_path().empty())
                std::filesystem::create_directories(File.parent_path());
            auto temp = File;
            temp += ".tmp";
            std::ofstream out(temp, std::ios::trunc);
            out << "LEEROY_SIM_CLOCK_V1 " << std::setprecision(17) << Speed << ' '
                << wall << ' ' << game << '\n';
            out.flush();
            if (!out)
                throw std::runtime_error("Cannot write LEEROY_SIM_CLOCK: " + temp.string());
            out.close();
            if (!out)
                throw std::runtime_error("Cannot close LEEROY_SIM_CLOCK: " + temp.string());
#ifdef _WIN32
            if (!MoveFileExW(temp.c_str(), File.c_str(), MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH))
            {
                auto error = GetLastError();
                if (error == ERROR_SHARING_VIOLATION || error == ERROR_LOCK_VIOLATION || error == ERROR_ACCESS_DENIED)
                    return false;
                throw std::runtime_error("Cannot replace LEEROY_SIM_CLOCK: " + File.string());
            }
#else
            std::filesystem::rename(temp, File);
#endif
            LastSave = Steady::now();
            FirstSaveFailure = Steady::time_point::min();
            return true;
        }

        void Save()
        {
            auto deadline = Steady::now() + std::chrono::milliseconds(1500);
            while (!SaveOnce())
            {
                if (Steady::now() >= deadline)
                    throw std::runtime_error("Cannot replace LEEROY_SIM_CLOCK after bounded retries: " + File.string());
                std::this_thread::sleep_for(std::chrono::milliseconds(10));
            }
        }
    };

    inline Clock& Get()
    {
        static Clock clock;
        return clock;
    }

    inline auto SteadyNow() { auto& clock = Get(); return clock.RealStart + clock.Elapsed(); }
    inline auto SystemNow() { return Get().SystemNow(); }
    inline double Speed() { return Get().Speed; }
    inline auto RealMilliseconds()
    {
        return std::chrono::duration_cast<std::chrono::milliseconds>(Steady::now().time_since_epoch()).count();
    }
    inline auto RealSleep(std::chrono::milliseconds duration)
    {
        return std::chrono::duration_cast<std::chrono::microseconds>(duration / Speed());
    }
    inline void Checkpoint(bool force = false)
    {
        auto& clock = Get();
        if (force)
            clock.Save();
        else
        {
            auto now = Steady::now();
            if (now - clock.LastSave < std::chrono::seconds(1) || now < clock.NextSaveAttempt)
                return;
            // A short reader lock must not stall the simulation's update loop.
            if (!clock.SaveOnce())
            {
                if (clock.FirstSaveFailure == Steady::time_point::min())
                    clock.FirstSaveFailure = now;
                if (now - clock.FirstSaveFailure >= std::chrono::milliseconds(1500))
                    throw std::runtime_error("Cannot replace LEEROY_SIM_CLOCK after bounded retries: " + clock.File.string());
                clock.NextSaveAttempt = now + std::chrono::milliseconds(20);
            }
        }
    }
}
#endif
