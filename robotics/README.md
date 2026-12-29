# Robotics runtime and scheduling

Run from repository root with Python 3.10+.

    python -m unittest discover -s tests -p test_robotics.py
    python -m robotics.bench

500 plans per algorithm, 256 tasks in two layers. Peak Python allocations
are sampled separately for one plan. P99 is nearest-rank whole-plan time.
This Python experiment measures planning only, independent of C++ runtime baselines.

Use Ubuntu 24.04, ROS 2 Jazzy, Gazebo Harmonic and ros-jazzy-ros-gz.
Source /opt/ros/jazzy/setup.bash in each terminal. Run separately:

    gz sim -r robotics/lab.sdf
    ros2 run ros_gz_bridge parameter_bridge '/imu@sensor_msgs/msg/Imu[gz.msgs.IMU' '/scan@sensor_msgs/msg/LaserScan[gz.msgs.LaserScan'
    bash robotics/run.sh
    ros2 bag record -o lab_bag /imu /scan

Stop recording after 20 seconds. Stop the bridge and simulation before replay:

    ros2 bag play lab_bag --loop

Check logs for independent batches and drop counts. Stop playback for over
10 seconds to trigger a stale-input failure, then resume during a retry.
The launcher allows three restarts and caps each session at one hour.
This static rig tests transport and preprocessing only. The heap defines
submission order, not OS thread priorities. No hardware timing guarantee.
