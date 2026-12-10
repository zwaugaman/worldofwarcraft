// Standalone integration probe: compile with a C++17+ compiler, no AzerothCore dependencies.
#include "SimulationClock.h"
#include <iostream>
#include <thread>

int main(int argc, char** argv)
{
    try
    {
        auto& clock = SimulationClock::Get();
        if (argc > 1 && std::string(argv[1]) == "--runtime-lock")
        {
            clock.LastSave -= std::chrono::seconds(2);
            std::cout << "{\"ready\":true}" << std::endl;
            std::cin.get();
            int frames = 0;
            while (frames < 32)
            {
                SimulationClock::Checkpoint();
                ++frames;
            }
            // The parent keeps its reader handle open until this acknowledgment.
            // A blocking checkpoint cannot pass merely because it later retries
            // successfully after that handle is released.
            std::cout << "{\"frames\":" << frames << ",\"checkpoint_pending\":"
                      << (clock.FirstSaveFailure != SimulationClock::Steady::time_point::min() ? "true" : "false")
                      << "}" << std::endl;
            std::cin.get();
            SimulationClock::Checkpoint(true);
            std::cout << "{\"saved\":true}" << std::endl;
            return 0;
        }
        if (argc > 1 && std::string(argv[1]) == "--skew-origin")
            clock.SystemStart -= std::chrono::hours(1);
        auto real = SimulationClock::Steady::now();
        auto game = SimulationClock::SystemNow();
        auto steady = SimulationClock::SteadyNow();
        std::this_thread::sleep_for(std::chrono::milliseconds(120));
        auto gameElapsed = std::chrono::duration<double>(SimulationClock::SystemNow() - game).count();
        auto steadyElapsed = std::chrono::duration<double>(SimulationClock::SteadyNow() - steady).count();
        auto realElapsed = std::chrono::duration<double>(SimulationClock::Steady::now() - real).count();
        SimulationClock::Checkpoint(true);
        std::cout << std::setprecision(17) << "{\"speed\":" << clock.Speed
                  << ",\"real\":" << realElapsed << ",\"game\":" << gameElapsed
                  << ",\"steady\":" << steadyElapsed << "}\n";
    }
    catch (std::exception const& error)
    {
        std::cerr << error.what() << '\n';
        return 2;
    }
}
