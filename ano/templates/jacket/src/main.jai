#import "Basic";

main :: () {
    print("Hello from Arturo!\n");
}

#if OS == .NONE {
    Uno :: #import "Extensions/Embedded/Boards/Arduino_Uno";

    // On reset the Uno board module initializes the runtime and its serial console.
    #program_export "jai_start"
    reset :: () #c_call #no_context {
        Uno.start(main);
    }
}
